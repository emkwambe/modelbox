"""The decision ledger over HTTP, authenticated as production does.

Every request carries a real bearer token or a real ``X-API-Key``
(`tests/_real_auth.py`); nothing overrides who the caller is.

* **The record holds over HTTP.** A history driven through every route leaves
  each ``decisions`` row equal to the fold of its events, and every decided row
  pointing at a human decided event, both read by raw SQL (the store tests'
  own checks, reused).
* **The recorder is the caller.** A body naming a recorder is a 422. A body
  naming an actor must name the channel; ``portal`` is not one a body can pick.
* **Only the person recorded as deciding attests or rejects**, at VIEWER.
* **API keys add to a record but never settle it.** Exactly the routes that
  settle carry `require_person_signed_in`; a key is refused there and the same
  person signed in is not, so the refusal is the credential's alone.
* **A blocking decision cannot be superseded here**, and a refusal writes
  nothing.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

import pytest
import pytest_asyncio
from fastapi import Depends, FastAPI
from fastapi.routing import APIRoute
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import require_person_signed_in, require_resource_role
from app.main import create_app
from app.models.metadata_store import DataModel, Decision
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)
from tests.test_decision_store import (
    _check_decided_rows_are_human,
    _check_rows_rederive,
)
from tests.test_route_policy import _calls, _served

_V1 = "/api/v1"

#: The routes that settle what a record says. An API key may open, propose,
#: comment and cite evidence, which add to a record without settling it, and
#: nothing else: a key acts for an automation, and settling needs a person.
PERSON_ONLY = {
    ("POST", f"{_V1}/decisions/{{decision_id}}/decide"),
    ("POST", f"{_V1}/decisions/{{decision_id}}/attest"),
    ("POST", f"{_V1}/decisions/{{decision_id}}/reject"),
    ("POST", f"{_V1}/decisions/{{decision_id}}/supersede"),
    ("POST", f"{_V1}/decisions/{{decision_id}}/evidence/{{evidence_id}}/withdraw"),
    ("PUT", f"{_V1}/decisions/{{decision_id}}/assignee"),
    ("PUT", f"{_V1}/decisions/{{decision_id}}/domain-owner"),
    ("POST", f"{_V1}/decisions/{{decision_id}}/changes"),
    ("POST", f"{_V1}/decisions/{{decision_id}}/sign-off"),
    ("POST", f"{_V1}/decisions/{{decision_id}}/unblock"),
    ("POST", f"{_V1}/decisions/{{decision_id}}/supersede-blocking"),
    ("POST", f"{_V1}/decisions/{{decision_id}}/elements/remove"),
}


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for s in sqlite_session(monkeypatch):
        yield s


@pytest_asyncio.fixture
async def world(session: AsyncSession) -> dict[str, Any]:
    member = await make_user(session, "member@example.com")
    colleague = await make_user(session, "colleague@example.com")
    stakeholder = await make_user(session, "stakeholder@example.com")
    admin = await make_user(session, "admin@example.com")
    outsider = await make_user(session, "outsider@example.com")
    ws = await make_workspace(session, "W", {member: "MEMBER", colleague: "MEMBER", stakeholder: "VIEWER",
                                             admin: "ADMIN"})
    other = await make_workspace(session, "Other", {outsider: "ADMIN", admin: "ADMIN"})
    model = DataModel(workspace_id=ws.workspace_id, title="Customers", target_dialect="postgres")
    session.add(model)
    await session.commit()
    return {"member": member, "colleague": colleague, "stakeholder": stakeholder, "admin": admin,
            "outsider": outsider, "ws": ws, "other": other, "model": model}


async def _ok(response: Any, *codes: int) -> dict[str, Any]:
    assert response.status_code in codes, f"{response.request.url}: {response.status_code} {response.text[:500]}"
    return response.json() if response.content else {}


def _ws(w: dict[str, Any]) -> str:
    return f"{_V1}/workspaces/{w['ws'].workspace_id}/decisions"


async def _open(c: Any, w: dict[str, Any], headers: dict[str, str], **body: Any) -> dict[str, Any]:
    return await _ok(await c.post(_ws(w), headers=headers, json={"question": "What is a customer?", **body}), 201)


async def _proposed(c: Any, w: dict[str, Any], headers: dict[str, str], **body: Any) -> tuple[str, str]:
    """A decision with one proposal: (decision id, proposal event id)."""
    opened = await _open(c, w, headers, **body)
    did = opened["decision_id"]
    after = await _ok(await c.post(f"{_V1}/decisions/{did}/proposals", headers=headers,
                                   json={"hypothesis": "one row per person", "confidence": 0.7}), 200)
    return did, after["events"][-1]["event_id"]


async def _count(session: AsyncSession, sql: str) -> int:
    """Raw SQL on the session the app writes through, so it sees every flushed row."""
    return int((await session.execute(text(sql))).scalar_one())


async def _key(c: Any, w: dict[str, Any], cap: str = "MEMBER") -> dict[str, str]:
    minted = await _ok(await c.post(f"{_V1}/auth/api-keys", headers=bearer(w["admin"]),
                                    json={"name": "agent", "workspace_id": str(w["ws"].workspace_id),
                                          "role_cap": cap}), 201)
    return {"X-API-Key": minted["api_key"]}


# ---------------------------------------------------------------------------
# The record, over HTTP
# ---------------------------------------------------------------------------
async def test_a_history_driven_over_http_stays_re_derivable_and_human(session, world) -> None:
    w, m = world, bearer(world["member"])
    model = str(w["model"].model_id)
    async with real_client(session) as c:
        # Decided by the member themself: attested at once.
        own, proposal = await _proposed(c, w, m, elements=[{"model_id": model, "entity_name": "customers"}])
        decided = await _ok(await c.post(f"{_V1}/decisions/{own}/decide", headers=m, json={"accepts": proposal}), 200)
        assert (decided["status"], decided["attestation_status"]) == ("decided", "attested")
        await _ok(await c.post(f"{_V1}/decisions/{own}/changes", headers=m,
                               json={"model_id": model, "version": 2}), 200)
        # Decided by the stakeholder in a workshop, recorded by the member.
        theirs, proposal = await _proposed(c, w, m)
        recorded = await _ok(await c.post(f"{_V1}/decisions/{theirs}/decide", headers=m, json={
            "accepts": proposal, "actor": {"user_id": str(w["stakeholder"].user_id)}, "channel": "workshop",
            "occurred_on": "2026-12-15"}), 200)
        assert recorded["attestation_status"] == "recorded"
        attested = await _ok(await c.post(f"{_V1}/decisions/{theirs}/attest", headers=bearer(w["stakeholder"])), 200)
        assert attested["attestation_status"] == "attested"
        # Recorded for them again, and rejected by them: back to proposed.
        again, proposal = await _proposed(c, w, m)
        await _ok(await c.post(f"{_V1}/decisions/{again}/decide", headers=m, json={
            "accepts": proposal, "actor": {"user_id": str(w["stakeholder"].user_id)}, "channel": "email"}), 200)
        rejected = await _ok(await c.post(f"{_V1}/decisions/{again}/reject", headers=bearer(w["stakeholder"]),
                                          json={"reason": "I said one row per account"}), 200)
        assert (rejected["status"], rejected["decided_event_id"]) == ("proposed", None)
        # A named person with no account, comments, evidence, assignee, supersede.
        named = await _open(c, w, m, actor={"name": "J. Ortiz (Finance)"}, channel="imported_document")
        nid = named["decision_id"]
        assert named["events"][0]["actor_kind"] == "named"
        await _ok(await c.post(f"{_V1}/decisions/{nid}/comments", headers=m, json={"text": "Finance disagrees"}), 200)
        cited = await _ok(await c.post(f"{_V1}/decisions/{nid}/evidence", headers=m,
                                       json={"kind": "note", "ref_text": "Finance counts accounts"}), 200)
        evidence = cited["evidence"][0]["evidence_id"]
        withdrawn = await _ok(await c.post(f"{_V1}/decisions/{nid}/evidence/{evidence}/withdraw", headers=m), 200)
        assert withdrawn["evidence"][0]["withdrawn"] is True
        await _ok(await c.put(f"{_V1}/decisions/{nid}/assignee", headers=m,
                              json={"assignee_user_id": str(w["colleague"].user_id)}), 200)
        replacement = await _ok(await c.post(f"{_V1}/decisions/{nid}/supersede", headers=m,
                                             json={"question": "What is a household?"}), 201)
        assert replacement["status"] == "open" and replacement["assignee_user_id"] == str(w["colleague"].user_id)
        listed = await _ok(await c.get(_ws(w), headers=bearer(w["stakeholder"])), 200)
    assert len(listed["decisions"]) == 5
    assert await _check_rows_rederive(session) == 5
    await _check_decided_rows_are_human(session)
    # Every event has its audit event, written with it.
    assert await _count(session, "SELECT count(*) FROM decision_events") == await _count(
        session, "SELECT count(*) FROM audit_event WHERE resource_type = 'decision'")


async def test_the_recorder_is_the_caller_and_never_a_body_field(session, world) -> None:
    m = bearer(world["member"])
    async with real_client(session) as c:
        did, proposal = await _proposed(c, world, m)
        url = f"{_V1}/decisions/{did}/decide"
        forged = await c.post(url, headers=m, json={"accepts": proposal,
                                                    "recorder_user_id": str(world["colleague"].user_id)})
        assert forged.status_code == 422
        no_channel = await c.post(url, headers=m, json={"accepts": proposal,
                                                        "actor": {"user_id": str(world["colleague"].user_id)}})
        assert no_channel.status_code == 422
        portal = await c.post(url, headers=m, json={"accepts": proposal, "channel": "portal",
                                                    "actor": {"user_id": str(world["colleague"].user_id)}})
        assert portal.status_code == 422
        stranger = await c.post(url, headers=m, json={"accepts": proposal, "channel": "workshop",
                                                      "actor": {"user_id": str(world["outsider"].user_id)}})
        assert stranger.status_code == 409 and "member of this workspace" in stranger.text
        assert await _count(session, "SELECT count(*) FROM decision_events WHERE kind = 'decided'") == 0
        # Control: the same request, well formed, is recorded with the caller as recorder.
        body = await _ok(await c.post(url, headers=m, json={
            "accepts": proposal, "channel": "workshop", "actor": {"user_id": str(world["colleague"].user_id)}}), 200)
    event = body["events"][-1]
    assert (event["recorder_user_id"], event["actor_user_id"], event["channel"]) == (
        str(world["member"].user_id), str(world["colleague"].user_id), "workshop")


async def test_only_the_person_recorded_as_deciding_attests_it(session, world) -> None:
    w, m = world, bearer(world["member"])
    async with real_client(session) as c:
        did, proposal = await _proposed(c, w, m)
        await _ok(await c.post(f"{_V1}/decisions/{did}/decide", headers=m, json={
            "accepts": proposal, "actor": {"user_id": str(w["stakeholder"].user_id)}, "channel": "workshop"}), 200)
        for who in ("member", "colleague", "admin"):
            refused = await c.post(f"{_V1}/decisions/{did}/attest", headers=bearer(w[who]))
            assert refused.status_code == 409, who
            refused = await c.post(f"{_V1}/decisions/{did}/reject", headers=bearer(w[who]))
            assert refused.status_code == 409, who
        outside = await c.post(f"{_V1}/decisions/{did}/attest", headers=bearer(w["outsider"]))
        assert outside.status_code == 403
        assert await _count(session, "SELECT count(*) FROM decision_events WHERE kind IN "
                                     "('attested', 'attestation_rejected')") == 0
        # Control: the stakeholder, a VIEWER, can.
        await _ok(await c.post(f"{_V1}/decisions/{did}/attest", headers=bearer(w["stakeholder"])), 200)


async def test_a_viewer_reads_but_does_not_record(session, world) -> None:
    w = world
    async with real_client(session) as c:
        did, _ = await _proposed(c, w, bearer(w["member"]))
        v = bearer(w["stakeholder"])
        await _ok(await c.get(f"{_V1}/decisions/{did}", headers=v), 200)
        for method, url, body in (("post", _ws(w), {"question": "Q"}),
                                  ("post", f"{_V1}/decisions/{did}/proposals", {"hypothesis": "h"}),
                                  ("post", f"{_V1}/decisions/{did}/comments", {"text": "t"})):
            assert (await getattr(c, method)(url, headers=v, json=body)).status_code == 403, url
        assert (await c.get(f"{_V1}/decisions/{did}", headers=bearer(w["outsider"]))).status_code == 403


async def test_a_blocking_decision_is_not_superseded_here_and_a_refusal_writes_nothing(session, world) -> None:
    m = bearer(world["member"])
    async with real_client(session) as c:
        blocking = (await _open(c, world, m, blocking=True))["decision_id"]
        before = await _count(session, "SELECT count(*) FROM decision_events")
        audits = await _count(session, "SELECT count(*) FROM audit_event")
        refused = await c.post(f"{_V1}/decisions/{blocking}/supersede", headers=m, json={"question": "Q2"})
        assert refused.status_code == 409 and "approver" in refused.text
        assert await _count(session, "SELECT count(*) FROM decision_events") == before
        assert await _count(session, "SELECT count(*) FROM audit_event") == audits
        assert await _count(session, "SELECT count(*) FROM decisions") == 1
        # Control: a non-blocking one is superseded through the same route.
        free = (await _open(c, world, m))["decision_id"]
        await _ok(await c.post(f"{_V1}/decisions/{free}/supersede", headers=m, json={"question": "Q2"}), 201)


# ---------------------------------------------------------------------------
# API keys
# ---------------------------------------------------------------------------
async def test_a_key_adds_to_a_record_and_says_so(session, world) -> None:
    async with real_client(session) as c:
        key = await _key(c, world)
        did, _ = await _proposed(c, world, key)
        await _ok(await c.post(f"{_V1}/decisions/{did}/comments", headers=key, json={"text": "from CI"}), 200)
        body = await _ok(await c.post(f"{_V1}/decisions/{did}/evidence", headers=key,
                                      json={"kind": "note", "ref_text": "pipeline run 42"}), 200)
    rows = (await session.execute(text("SELECT credential, api_key_id, recorder_user_id FROM decision_events"))).all()
    assert len(rows) == 4 and {r.credential for r in rows} == {"api_key"}
    assert all(r.api_key_id is not None for r in rows)
    assert {str(uuid.UUID(str(r.recorder_user_id))) for r in rows} == {str(world["admin"].user_id)}
    assert body["events"][-1]["credential"] == "api_key"


async def test_a_key_cannot_settle_and_the_same_person_signed_in_can(session, world) -> None:
    """The key's creator is the ADMIN; with MEMBER rights the routes are open to
    it, so a refusal here is the credential's, and the same person through a
    bearer token is the control."""
    w, admin = world, bearer(world["admin"])
    async with real_client(session) as c:
        key = await _key(c, w)
        did, proposal = await _proposed(c, w, admin)
        cited = await _ok(await c.post(f"{_V1}/decisions/{did}/evidence", headers=admin,
                                       json={"kind": "note", "ref_text": "n"}), 200)
        evidence = cited["evidence"][0]["evidence_id"]
        free = (await _open(c, w, admin))["decision_id"]
        acts = [
            ("post", f"{_V1}/decisions/{did}/evidence/{evidence}/withdraw", None),
            ("put", f"{_V1}/decisions/{did}/assignee", {"assignee_user_id": None}),
            ("post", f"{_V1}/decisions/{did}/changes", {"model_id": str(w["model"].model_id), "version": 1}),
            ("post", f"{_V1}/decisions/{did}/decide", {"accepts": proposal}),
            ("post", f"{_V1}/decisions/{did}/attest", None),
            ("post", f"{_V1}/decisions/{did}/reject", None),
            ("post", f"{_V1}/decisions/{free}/supersede", {"question": "Q2"}),
        ]
        before = await _count(session, "SELECT count(*) FROM decision_events")
        for method, url, body in acts:
            refused = await getattr(c, method)(url, headers=key, **({"json": body} if body is not None else {}))
            assert refused.status_code == 403 and "person signed in" in refused.text, url
        assert await _count(session, "SELECT count(*) FROM decision_events") == before
        # Control: the same person, signed in, does each.
        for method, url, body in acts:
            await _ok(await getattr(c, method)(url, headers=admin, **({"json": body} if body is not None else {})),
                      200, 201)


def _person_problems(app: FastAPI, expected: set[tuple[str, str]]) -> list[str]:
    """Decision routes whose chain carries `require_person_signed_in` exactly
    when they are in ``expected``. The check, shared with its negative control."""
    problems = []
    for key, route in sorted(_served(app).items()):
        if not key[1].startswith((f"{_V1}/decisions", f"{_V1}/workspaces/{{workspace_id}}/decisions")):
            continue
        carries = require_person_signed_in in list(_calls(route.dependant))
        if carries != (key in expected):
            problems.append(f"{key[0]} {key[1]}: {'refuses' if carries else 'admits'} an API key")
    return problems


def test_exactly_the_settling_routes_refuse_an_api_key() -> None:
    app = create_app()
    assert PERSON_ONLY <= set(_served(app)), "precondition: every listed route is served"
    assert _person_problems(app, PERSON_ONLY) == []


_MEMBER = require_resource_role("MEMBER", Decision, "decision_id", "path")


async def _unguarded_decide(  # pragma: no cover - never requested
    decision: Annotated[Any, Depends(_MEMBER)],
) -> None:
    return None


def test_negative_control_a_settling_route_without_the_guard_fails() -> None:
    """The decide route as if its key refusal were removed."""
    weakened = FastAPI()
    weakened.post(f"{_V1}/decisions/{{decision_id}}/decide")(_unguarded_decide)
    assert any(isinstance(r, APIRoute) for r in weakened.routes)
    assert _person_problems(weakened, PERSON_ONLY) == [
        f"POST {_V1}/decisions/{{decision_id}}/decide: admits an API key"]


async def test_a_key_for_another_workspace_reaches_nothing_here(session, world) -> None:
    async with real_client(session) as c:
        did = (await _open(c, world, bearer(world["member"])))["decision_id"]
        minted = await _ok(await c.post(f"{_V1}/auth/api-keys", headers=bearer(world["admin"]), json={
            "name": "other", "workspace_id": str(world["other"].workspace_id), "role_cap": "ADMIN"}), 201)
        key = {"X-API-Key": minted["api_key"]}
        assert (await c.get(f"{_V1}/decisions/{did}", headers=key)).status_code == 403
        assert (await c.post(f"{_V1}/decisions/{did}/comments", headers=key, json={"text": "t"})).status_code == 403


# ---------------------------------------------------------------------------
# The domain owner (migration 0033)
# ---------------------------------------------------------------------------
async def test_the_domain_owner_changes_by_an_event_and_the_row_follows(session, world) -> None:
    m = bearer(world["member"])
    async with real_client(session) as c:
        did = (await _open(c, world, m))["decision_id"]
        url = f"{_V1}/decisions/{did}/domain-owner"
        named = await _ok(await c.put(url, headers=m, json={"domain_owner": "Finance"}), 200)
        assert named["domain_owner"] == "Finance" and named["events"][-1]["kind"] == "domain_owner_changed"
        again = await c.put(url, headers=m, json={"domain_owner": "Finance"})
        assert again.status_code == 409, "an unchanged owner records nothing"
        assert (await c.put(url, headers=m, json={"domain_owner": "  "})).status_code == 409
        cleared = await _ok(await c.put(url, headers=m, json={"domain_owner": None}), 200)
        assert cleared["domain_owner"] is None
        viewer = await c.put(url, headers=bearer(world["stakeholder"]), json={"domain_owner": "Sales"})
        assert viewer.status_code == 403
    assert await _count(session, "SELECT count(*) FROM decision_events WHERE kind = 'domain_owner_changed'") == 2
    assert await _check_rows_rederive(session) == 1


async def _domain_owner_by_key(session: AsyncSession, world: dict[str, Any],
                               overrides: dict[object, object] | None = None) -> tuple[int, str]:
    """A MEMBER-capped key names a domain owner; returns its status and the
    decision's id. The key's creator (the ADMIN) is the control's caller."""
    async with real_client(session, overrides) as c:
        key = await _key(c, world)
        did = (await _open(c, world, bearer(world["admin"])))["decision_id"]
        response = await c.put(f"{_V1}/decisions/{did}/domain-owner", headers=key, json={"domain_owner": "Finance"})
    return response.status_code, did


async def test_a_key_cannot_name_the_domain_owner_and_the_same_person_signed_in_can(session, world) -> None:
    status, did = await _domain_owner_by_key(session, world)
    assert status == 403
    assert await _count(session, "SELECT count(*) FROM decision_events WHERE kind = 'domain_owner_changed'") == 0
    # Control: the key's creator, signed in, names it through the same route.
    async with real_client(session) as c:
        await _ok(await c.put(f"{_V1}/decisions/{did}/domain-owner", headers=bearer(world["admin"]),
                              json={"domain_owner": "Finance"}), 200)


async def test_negative_control_without_the_guard_a_key_names_the_domain_owner(session, world) -> None:
    """The guard replaced by a no-op; who the caller is is still resolved for
    real. The same key request now gets in, and the record shows it came
    through a key, so the test above fails for the guard's absence alone."""
    status, _ = await _domain_owner_by_key(session, world, {require_person_signed_in: lambda: None})
    assert status == 200
    rows = (await session.execute(text(
        "SELECT credential FROM decision_events WHERE kind = 'domain_owner_changed'"))).all()
    assert [r.credential for r in rows] == ["api_key"]
