"""Separation of duties on the decision ledger, over HTTP with real credentials.

Whoever shaped a blocking decision cannot settle it: not by signing it off,
turning ``blocking`` off, superseding it or removing elements it governs. The
rule lives in the store (``app.services.separation``, called by
``decision_store``), so every route that settles inherits it.

Every refusal here has a negative control that is seen to fail:

* the check replaced by one that allows, and the proposer settles their own
  decision through each route;
* the key guard replaced by a no-op, and an API key settles through each route;
* the eligibility count emptied, and a single-operator exception is granted
  while a second approver exists;
* the row lock replaced by a plain read, and two concurrent sign-offs both land
  (PostgreSQL only: SQLite has no row locks).

The proposer in these tests holds ADMIN, above APPROVER, so a refusal is
separation's and never the role's; an OWNER is refused the same way.
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from collections.abc import AsyncIterator, Sequence
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import require_person_signed_in
from app.models.metadata_store import DataModel, Decision, WorkspaceMember
from app.services import decision_store as store
from app.services import separation
from tests._real_auth import (
    bearer,
    make_user,
    make_workspace,
    real_client,
    sqlite_session,
)
from tests._test_db import DATABASE_ENV
from tests.test_decision_store import _check_rows_rederive

_V1 = "/api/v1"


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for s in sqlite_session(monkeypatch):
        yield s


@pytest_asyncio.fixture
async def world(session: AsyncSession) -> dict[str, Any]:
    proposer = await make_user(session, "proposer@example.com")
    second = await make_user(session, "second@example.com")
    owner = await make_user(session, "owner@example.com")
    member = await make_user(session, "member@example.com")
    solo = await make_user(session, "solo@example.com")
    helper = await make_user(session, "helper@example.com")
    ws = await make_workspace(session, "W", {proposer: "ADMIN", second: "APPROVER", owner: "OWNER",
                                             member: "MEMBER"})
    # One approver and a MEMBER: nobody else can settle what the approver shapes.
    alone = await make_workspace(session, "Alone", {solo: "OWNER", helper: "MEMBER"})
    model = DataModel(workspace_id=ws.workspace_id, title="Orders", target_dialect="postgres")
    solo_model = DataModel(workspace_id=alone.workspace_id, title="Ledger", target_dialect="postgres")
    session.add_all([model, solo_model])
    await session.commit()
    return {"proposer": proposer, "second": second, "owner": owner, "member": member, "solo": solo,
            "helper": helper, "ws": ws, "alone": alone, "model": model, "solo_model": solo_model}


async def _ok(response: Any, *codes: int) -> dict[str, Any]:
    assert response.status_code in codes, f"{response.request.url}: {response.status_code} {response.text[:500]}"
    return response.json() if response.content else {}


async def _count(session: AsyncSession, sql: str) -> int:
    return int((await session.execute(text(sql))).scalar_one())


def _elements(model: Any) -> list[dict[str, str]]:
    return [{"model_id": str(model.model_id), "entity_name": "orders"},
            {"model_id": str(model.model_id), "entity_name": "order_lines"}]


async def _shaped(c: Any, w: dict[str, Any], who: str, *, workspace: str = "ws", model: str = "model",
                  decide: bool = True, headers: dict[str, str] | None = None) -> tuple[str, str]:
    """A blocking decision opened, proposed and (unless ``decide`` is false)
    decided by ``who``. Returns (decision id, proposal event id)."""
    h = headers or bearer(w[who])
    opened = await _ok(await c.post(f"{_V1}/workspaces/{w[workspace].workspace_id}/decisions", headers=h, json={
        "question": "What is an order?", "blocking": True, "elements": _elements(w[model])}), 201)
    did = opened["decision_id"]
    proposed = await _ok(await c.post(f"{_V1}/decisions/{did}/proposals", headers=h,
                                      json={"hypothesis": "one row per order"}), 200)
    proposal = proposed["events"][-1]["event_id"]
    if decide:
        await _ok(await c.post(f"{_V1}/decisions/{did}/decide", headers=bearer(w[who]),
                               json={"accepts": proposal}), 200)
    return did, proposal


#: Each settling route: its path after the decision, its body, and its success code.
ROUTES: dict[str, tuple[str, dict[str, Any] | None, int]] = {
    "sign-off": ("sign-off", None, 200),
    "unblock": ("unblock", None, 200),
    "supersede-blocking": ("supersede-blocking", {"question": "What is an order, per Finance?"}, 201),
    "elements/remove": ("elements/remove", {"elements": "ORDERS"}, 200),
}


def _body(route: str, w: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    body = dict(ROUTES[route][1] or {})
    if body.get("elements") == "ORDERS":
        body["elements"] = _elements(w["model"])[:1]
    return {**body, **(extra or {})}


async def _settle(c: Any, w: dict[str, Any], route: str, did: str, headers: dict[str, str],
                  extra: dict[str, Any] | None = None) -> Any:
    return await c.post(f"{_V1}/decisions/{did}/{ROUTES[route][0]}", headers=headers, json=_body(route, w, extra))


async def _writes(session: AsyncSession) -> tuple[int, int, int]:
    return (await _count(session, "SELECT count(*) FROM decision_events"),
            await _count(session, "SELECT count(*) FROM audit_event"),
            await _count(session, "SELECT count(*) FROM separation_exceptions"))


# ---------------------------------------------------------------------------
# The proposer is refused; a second person is not
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("route", list(ROUTES))
async def test_the_proposer_is_refused_and_a_second_approver_settles(session, world, route) -> None:
    w = world
    async with real_client(session) as c:
        did, _ = await _shaped(c, w, "proposer")
        before = await _writes(session)
        refused = await _settle(c, w, route, did, bearer(w["proposer"]))
        assert refused.status_code == 403, refused.text
        # The second approver and the OWNER; the proposer's ADMIN does not count.
        assert "shaped" in refused.text and "2 other eligible approvers" in refused.text
        assert await _writes(session) == before, "a refusal writes nothing"
        # Control: the second approver, through the same route.
        settled = await _ok(await _settle(c, w, route, did, bearer(w["second"])), ROUTES[route][2])
    if route == "supersede-blocking":
        assert settled["blocking"] is True, "the replacement inherits blocking"
        assert settled["decision_id"] != did
    if route == "sign-off":
        assert settled["settled_by"] == "sign_off"
    if route == "unblock":
        assert settled["blocking"] is False
    if route == "elements/remove":
        assert [e["entity_name"] for e in settled["elements"]] == ["order_lines"]
    events = await store.events_of(session, uuid.UUID(did))
    assert events[-1].recorder_user_id == w["second"].user_id
    assert await _check_rows_rederive(session) >= 1


@pytest.mark.parametrize("route", list(ROUTES))
async def test_negative_control_without_the_check_the_proposer_settles(session, world, route,
                                                                     monkeypatch) -> None:
    """The check replaced by one that allows everyone: the same request from
    the proposer now succeeds, so the refusal above is the check's alone."""
    async def allow(*args: Any, **kwargs: Any) -> separation.Settlement:
        return separation.Settlement(exception=False)

    monkeypatch.setattr(separation, "check_settlement", allow)
    async with real_client(session) as c:
        did, _ = await _shaped(c, world, "proposer")
        await _ok(await _settle(c, world, route, did, bearer(world["proposer"])), ROUTES[route][2])


# ---------------------------------------------------------------------------
# An API key never settles
# ---------------------------------------------------------------------------
async def _owner_key(c: Any, w: dict[str, Any]) -> dict[str, str]:
    minted = await _ok(await c.post(f"{_V1}/auth/api-keys", headers=bearer(w["owner"]), json={
        "name": "agent", "workspace_id": str(w["ws"].workspace_id), "role_cap": "OWNER"}), 201)
    return {"X-API-Key": minted["api_key"]}


async def _by_key(session: AsyncSession, w: dict[str, Any], route: str,
                  overrides: dict[object, object] | None = None) -> tuple[int, str]:
    """The OWNER's key, uncapped, settles the proposer's decision. The OWNER
    did not shape it, so separation would allow the person; only the
    credential differs from the control."""
    async with real_client(session, overrides) as c:
        key = await _owner_key(c, w)
        did, _ = await _shaped(c, w, "proposer")
        response = await _settle(c, w, route, did, key)
    return response.status_code, did


@pytest.mark.parametrize("route", list(ROUTES))
async def test_a_key_cannot_settle_and_its_creator_signed_in_can(session, world, route) -> None:
    status, did = await _by_key(session, world, route)
    assert status == 403
    assert await _count(session, "SELECT count(*) FROM decision_events WHERE credential = 'api_key'") == 0
    async with real_client(session) as c:
        await _ok(await _settle(c, world, route, did, bearer(world["owner"])), ROUTES[route][2])


@pytest.mark.parametrize("route", list(ROUTES))
async def test_negative_control_without_the_guard_a_key_settles(session, world, route) -> None:
    status, _ = await _by_key(session, world, route, {require_person_signed_in: lambda: None})
    assert status == ROUTES[route][2]
    # Superseding also opens the replacement, through the same key.
    expected = 2 if route == "supersede-blocking" else 1
    assert await _count(session, "SELECT count(*) FROM decision_events WHERE credential = 'api_key'") == expected


# ---------------------------------------------------------------------------
# People, not credentials or roles
# ---------------------------------------------------------------------------
async def test_a_proposal_made_through_the_proposer_s_own_key_still_excludes_them(session, world) -> None:
    """Proposed through the proposer's API key, decided by a MEMBER: signing
    off through a bearer token is refused, because the key is the same person."""
    w = world
    async with real_client(session) as c:
        minted = await _ok(await c.post(f"{_V1}/auth/api-keys", headers=bearer(w["proposer"]), json={
            "name": "mine", "workspace_id": str(w["ws"].workspace_id), "role_cap": "MEMBER"}), 201)
        key = {"X-API-Key": minted["api_key"]}
        did, proposal = await _shaped(c, w, "member", headers=key, decide=False)
        await _ok(await c.post(f"{_V1}/decisions/{did}/decide", headers=bearer(w["member"]),
                               json={"accepts": proposal}), 200)
        detail = await _ok(await c.get(f"{_V1}/decisions/{did}", headers=bearer(w["second"])), 200)
        by_key = [e for e in detail["events"] if e["kind"] == "proposed"]
        assert by_key[0]["credential"] == "api_key" and by_key[0]["recorder_user_id"] == str(w["proposer"].user_id)
        refused = await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(w["proposer"]))
        assert refused.status_code == 403 and "proposed the answer decided" in refused.text
        # Control: someone who did not shape it.
        await _ok(await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(w["second"])), 200)


async def test_an_owner_who_shaped_it_is_refused_too(session, world) -> None:
    """The role ladder is not separation of duties."""
    w = world
    async with real_client(session) as c:
        did, _ = await _shaped(c, w, "owner")
        for route in ROUTES:
            refused = await _settle(c, w, route, did, bearer(w["owner"]))
            assert refused.status_code == 403 and "shaped" in refused.text, route
        await _ok(await _settle(c, w, "sign-off", did, bearer(w["second"])), 200)


async def test_recorded_on_behalf_shows_both_and_the_recorder_cannot_attest(session, world) -> None:
    """The proposer records a decision the second approver made in a workshop.
    The record keeps them apart; the proposer can neither attest nor sign off,
    and the actor's own attestation settles it."""
    w = world
    async with real_client(session) as c:
        did, proposal = await _shaped(c, w, "proposer", decide=False)
        await _ok(await c.post(f"{_V1}/decisions/{did}/decide", headers=bearer(w["proposer"]), json={
            "accepts": proposal, "actor": {"user_id": str(w["second"].user_id)}, "channel": "workshop"}), 200)
        detail = await _ok(await c.get(f"{_V1}/decisions/{did}", headers=bearer(w["proposer"])), 200)
        decided = detail["events"][-1]
        assert (decided["actor_user_id"], decided["recorder_user_id"], decided["channel"]) == (
            str(w["second"].user_id), str(w["proposer"].user_id), "workshop")
        assert (detail["attestation_status"], detail["settled_by"]) == ("recorded", None)
        attest = await c.post(f"{_V1}/decisions/{did}/attest", headers=bearer(w["proposer"]))
        assert attest.status_code == 409 and "only the person recorded as deciding" in attest.text
        sign = await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(w["proposer"]))
        assert sign.status_code == 403 and "recorded the decision" in sign.text
        # Control: the actor attests, and that settles it.
        attested = await _ok(await c.post(f"{_V1}/decisions/{did}/attest", headers=bearer(w["second"])), 200)
    assert (attested["attestation_status"], attested["settled_by"]) == ("attested", "attestation")


async def test_a_self_entered_decision_is_attested_but_not_settled(session, world) -> None:
    """Attested at once, because its actor entered it; settled only by someone
    else's sign-off, because that actor is also its recorder."""
    async with real_client(session) as c:
        did, _ = await _shaped(c, world, "proposer")
        own = await _ok(await c.get(f"{_V1}/decisions/{did}", headers=bearer(world["proposer"])), 200)
        assert (own["attestation_status"], own["settled_by"]) == ("attested", None)
        signed = await _ok(await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(world["second"])), 200)
    assert signed["settled_by"] == "sign_off"


async def test_an_undecided_decision_excludes_everyone_who_shaped_it(session, world) -> None:
    """Opened by the owner, proposed by the proposer: neither may unblock it."""
    w = world
    async with real_client(session) as c:
        opened = await _ok(await c.post(f"{_V1}/workspaces/{w['ws'].workspace_id}/decisions",
                                        headers=bearer(w["owner"]),
                                        json={"question": "What is an order?", "blocking": True}), 201)
        did = opened["decision_id"]
        await _ok(await c.post(f"{_V1}/decisions/{did}/proposals", headers=bearer(w["proposer"]),
                               json={"hypothesis": "one row per order"}), 200)
        owner = await c.post(f"{_V1}/decisions/{did}/unblock", headers=bearer(w["owner"]))
        assert owner.status_code == 403 and "opened it" in owner.text
        proposer = await c.post(f"{_V1}/decisions/{did}/unblock", headers=bearer(w["proposer"]))
        assert proposer.status_code == 403 and "proposed it" in proposer.text
        unblocked = await _ok(await c.post(f"{_V1}/decisions/{did}/unblock", headers=bearer(w["second"])), 200)
    assert unblocked["blocking"] is False


async def test_a_decided_event_is_signed_off_once(session, world) -> None:
    async with real_client(session) as c:
        did, _ = await _shaped(c, world, "proposer")
        await _ok(await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(world["second"])), 200)
        again = await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(world["owner"]))
    assert again.status_code == 409 and "already signed off by second@example.com" in again.text
    assert await _count(session, "SELECT count(*) FROM decision_events WHERE kind = 'signed_off'") == 1


async def test_blocking_is_turned_off_only_by_unblock_and_narrowed_only_by_remove(session, world) -> None:
    """The store refuses the settling direction through the ordinary acts, so
    no caller reaches it except through separation. Adding is the control."""
    w = world
    async with real_client(session) as c:
        did, _ = await _shaped(c, w, "proposer")
        member = await c.post(f"{_V1}/decisions/{did}/supersede", headers=bearer(w["member"]), json={"question": "Q"})
        assert member.status_code == 409 and "/supersede-blocking" in member.text
    decision = await session.get(Decision, uuid.UUID(did))
    assert decision is not None
    recorder = store.Recorder(w["second"].user_id, w["second"].email)
    with pytest.raises(store.Refused, match="unblocks it"):
        await store.change_blocking(session, decision, recorder, False)
    orders = store.ElementRef(w["model"].model_id, "orders")
    with pytest.raises(store.Refused, match="removes them"):
        await store.change_elements(session, decision, recorder, [orders])
    widened = [orders, store.ElementRef(w["model"].model_id, "order_lines"),
               store.ElementRef(w["model"].model_id, "returns")]
    await store.change_elements(session, decision, recorder, widened)
    assert len(await store.elements_of(session, decision.decision_id)) == 3


async def test_removing_elements_from_a_non_blocking_decision_needs_no_second_person_but_is_recorded(
        session, world) -> None:
    """Nothing is settled, so the proposer may; the removal is still a ledger
    event with its audit event. The blocking case is the control: refused."""
    w = world
    async with real_client(session) as c:
        opened = await _ok(await c.post(f"{_V1}/workspaces/{w['ws'].workspace_id}/decisions",
                                        headers=bearer(w["proposer"]),
                                        json={"question": "What is an order?", "elements": _elements(w["model"])}),
                           201)
        did = opened["decision_id"]
        before = await _count(session, "SELECT count(*) FROM audit_event WHERE action = 'DECISION_CHANGED'")
        removed = await _ok(await _settle(c, w, "elements/remove", did, bearer(w["proposer"])), 200)
        blocking, _ = await _shaped(c, w, "proposer")
        refused = await _settle(c, w, "elements/remove", blocking, bearer(w["proposer"]))
    event = removed["events"][-1]
    assert (event["kind"], event["recorder_user_id"]) == ("elements_changed", str(w["proposer"].user_id))
    assert [e["entity_name"] for e in event["payload"]["elements"]] == ["order_lines"]
    assert [e["entity_name"] for e in removed["elements"]] == ["order_lines"]
    assert await _count(session, "SELECT count(*) FROM audit_event WHERE action = 'DECISION_CHANGED'") == before + 1
    assert refused.status_code == 403
    assert await _check_rows_rederive(session) == 2


# ---------------------------------------------------------------------------
# The single-operator path
# ---------------------------------------------------------------------------
async def test_the_single_operator_exception_is_explicit_recorded_and_labelled(session, world) -> None:
    w = world
    async with real_client(session) as c:
        did, _ = await _shaped(c, w, "solo", workspace="alone", model="solo_model")
        unasked = await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(w["solo"]))
        assert unasked.status_code == 403 and "0 other eligible approvers" in unasked.text
        assert await _count(session, "SELECT count(*) FROM separation_exceptions") == 0
        signed = await _ok(await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(w["solo"]),
                                        json={"single_operator_exception": True}), 200)
    assert signed["settled_by"] == "single_operator_exception"
    event = signed["events"][-1]
    assert (event["kind"], event["payload"]["single_operator_exception"]) == ("signed_off", True)
    row = (await session.execute(text(
        "SELECT approval_ref, approver_user_id, eligible_count, excluded, members_snapshot "
        "FROM separation_exceptions"))).one()
    assert str(uuid.UUID(str(row.approval_ref))) == event["event_id"]
    assert str(uuid.UUID(str(row.approver_user_id))) == str(w["solo"].user_id)
    assert row.eligible_count == 0
    excluded = row.excluded if isinstance(row.excluded, dict) else json.loads(row.excluded)
    assert list(excluded) == [str(w["solo"].user_id)]
    assert await _count(session, "SELECT count(*) FROM audit_event "
                                 "WHERE action = 'SEPARATION_EXCEPTION_RECORDED'") == 1


async def _with_a_second_approver(session: AsyncSession, w: dict[str, Any], *, active: bool = True) -> None:
    approver = await make_user(session, "late-approver@example.com")
    approver.is_active = active
    session.add(WorkspaceMember(workspace_id=w["alone"].workspace_id, user_id=approver.user_id, role="APPROVER"))
    await session.commit()
    w["late"] = approver


async def test_the_exception_is_refused_while_anyone_else_is_eligible(session, world) -> None:
    w = world
    async with real_client(session) as c:
        did, _ = await _shaped(c, w, "solo", workspace="alone", model="solo_model")
        await _with_a_second_approver(session, w)
        before = await _writes(session)
        refused = await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(w["solo"]),
                               json={"single_operator_exception": True})
        assert refused.status_code == 409 and "1 other eligible approver can" in refused.text
        assert await _writes(session) == before
        # Control: the eligible approver signs off normally.
        await _ok(await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(w["late"])), 200)


async def test_negative_control_with_eligibility_emptied_the_exception_is_granted(session, world,
                                                                                monkeypatch) -> None:
    def nobody(members: Sequence[dict[str, object]], excluded: Any) -> list[dict[str, object]]:
        return []

    monkeypatch.setattr(separation, "eligible", nobody)
    async with real_client(session) as c:
        did, _ = await _shaped(c, world, "solo", workspace="alone", model="solo_model")
        await _with_a_second_approver(session, world)
        await _ok(await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(world["solo"]),
                               json={"single_operator_exception": True}), 200)
    assert await _count(session, "SELECT count(*) FROM separation_exceptions") == 1


async def test_an_inactive_approver_is_not_eligible(session, world) -> None:
    async with real_client(session) as c:
        did, _ = await _shaped(c, world, "solo", workspace="alone", model="solo_model")
        await _with_a_second_approver(session, world, active=False)
        await _ok(await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(world["solo"]),
                               json={"single_operator_exception": True}), 200)


async def test_an_exception_never_becomes_a_normal_sign_off_but_can_be_followed_by_one(session, world) -> None:
    w = world
    async with real_client(session) as c:
        did, _ = await _shaped(c, w, "solo", workspace="alone", model="solo_model")
        await _ok(await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(w["solo"]),
                               json={"single_operator_exception": True}), 200)
        await _with_a_second_approver(session, w)
        still = await _ok(await c.get(f"{_V1}/decisions/{did}", headers=bearer(w["solo"])), 200)
        assert still["settled_by"] == "single_operator_exception", "a new approver does not change the record"
        again = await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(w["solo"]),
                             json={"single_operator_exception": True})
        assert again.status_code == 409
        normal = await _ok(await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(w["late"])), 200)
    assert normal["settled_by"] == "sign_off"


async def test_an_exception_is_not_granted_to_someone_who_needs_none(session, world) -> None:
    async with real_client(session) as c:
        did, _ = await _shaped(c, world, "proposer")
        needless = await c.post(f"{_V1}/decisions/{did}/sign-off", headers=bearer(world["second"]),
                                json={"single_operator_exception": True})
    assert needless.status_code == 409 and "without an exception" in needless.text


# ---------------------------------------------------------------------------
# Concurrency (PostgreSQL: SQLite has no row locks)
# ---------------------------------------------------------------------------
_POSTGRES = pytest.mark.skipif(not os.environ.get(DATABASE_ENV),
                               reason="row locks need PostgreSQL; the CI job 'Backend Pytest (Postgres)' runs this")


async def _race(session: AsyncSession, w: dict[str, Any]) -> tuple[BaseException | None, int]:
    """Two approvers sign off one decided event from two sessions. The first
    holds its transaction open while the second starts. Returns the second's
    error, if any, and how many sign-offs were committed."""
    async with real_client(session) as c:
        did, _ = await _shaped(c, w, "proposer")
    await session.commit()
    maker = session.info["maker"]
    async with maker() as a, maker() as b:
        first = await a.get(Decision, uuid.UUID(did))
        later = await b.get(Decision, uuid.UUID(did))
        assert first is not None and later is not None
        await store.sign_off(a, first, store.Recorder(w["second"].user_id, w["second"].email))
        task = asyncio.create_task(store.sign_off(b, later, store.Recorder(w["owner"].user_id, w["owner"].email)))
        await asyncio.sleep(0.5)
        waited = not task.done()
        await a.commit()
        error: BaseException | None = None
        try:
            await task
            await b.commit()
        except store.Refused as exc:
            error = exc
            await b.rollback()
    async with maker() as check:
        count = await _count(check, "SELECT count(*) FROM decision_events WHERE kind = 'signed_off'")
    if error is not None:
        assert waited, "the second sign-off waited for the first's row lock"
    return error, count


@_POSTGRES
async def test_two_concurrent_sign_offs_record_exactly_one(session, world) -> None:
    error, count = await _race(session, world)
    assert count == 1
    assert error is not None and "already signed off by second@example.com" in str(error)


@_POSTGRES
async def test_negative_control_without_the_lock_both_sign_offs_land(session, world, monkeypatch) -> None:
    async def read_only(s: AsyncSession, decision: Decision) -> Decision:
        await s.flush()
        return decision

    monkeypatch.setattr(separation, "lock", read_only)
    error, count = await _race(session, world)
    assert (error, count) == (None, 2)
