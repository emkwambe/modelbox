"""The decision ledger's store: every change an event, and the row re-derivable from them.

Migration 0032's tables. Runs on SQLite by default and on PostgreSQL in the
Backend Pytest (Postgres) job.

* **One history.** Each decision's ``decisions`` row equals what
  :func:`decision_store.project` folds out of its ``decision_events`` alone,
  for a set of decisions that between them use every event kind. The row and
  the element links are read by raw SQL, from outside the store.
* **Decided means a person decided.** A raw-SQL query finds every decided row
  whose ``decided_event_id`` is not a ``decided`` event of that decision with
  a human actor; there must be none.
* **The caller's transaction.** An act rolled back leaves neither its event
  nor its audit event.
* **What the store refuses:** deciding without a proposal, the AI deciding, an
  attestation by anyone but the decided event's actor, recording on someone's
  behalf without naming the channel, evidence from another workspace, a
  mutable row cited without a snapshot, and any change to a superseded
  decision. A blocking decision's replacement is blocking, so superseding
  never unblocks (owner decision).

Negative controls: a row changed without an event fails the re-derivation
check; a decided row pointing at an AI proposal fails the human-decider check.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.metadata_store import (
    DECISION_EVENT_KINDS,
    AuditEvent,
    DataModel,
    Decision,
    DecisionEvent,
)
from app.services import decision_store as store
from tests._real_auth import make_user, make_workspace, sqlite_session


@pytest_asyncio.fixture
async def session(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    async for s in sqlite_session(monkeypatch):
        yield s


@pytest_asyncio.fixture
async def world(session: AsyncSession) -> dict[str, Any]:
    modeller = await make_user(session, "modeller@example.com")
    stakeholder = await make_user(session, "stakeholder@example.com")
    approver = await make_user(session, "approver@example.com")
    outsider = await make_user(session, "outsider@example.com")
    workspace = await make_workspace(session, "W", {modeller: "MEMBER", stakeholder: "VIEWER",
                                                    approver: "APPROVER"})
    other = await make_workspace(session, "Other", {outsider: "OWNER"})
    model = DataModel(workspace_id=workspace.workspace_id, title="sales", target_dialect="postgres")
    foreign_model = DataModel(workspace_id=other.workspace_id, title="theirs", target_dialect="postgres")
    session.add_all([model, foreign_model])
    await session.commit()
    return {"modeller": modeller, "stakeholder": stakeholder, "approver": approver, "outsider": outsider,
            "ws": workspace, "other": other, "model": model, "foreign_model": foreign_model}


def _r(user: Any, credential: str = "bearer") -> store.Recorder:
    return store.Recorder(user.user_id, user.email, credential, uuid.uuid4() if credential == "api_key" else None)


def _as_actor(user: Any) -> store.Actor:
    return store.Actor.person(user.user_id, user.email)


def _id(value: object) -> uuid.UUID | None:
    if value is None:
        return None
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


async def _every_kind(session: AsyncSession, w: dict[str, Any]) -> list[Decision]:
    """Decisions that between them append every event kind."""
    model = w["model"].model_id
    modeller, stakeholder, approver = _r(w["modeller"]), _r(w["stakeholder"]), _r(w["approver"])

    grain = await store.open_decision(
        session, w["ws"].workspace_id, "What is FACT_SALES' grain?", modeller, blocking=True,
        elements=[store.ElementRef(model, "fact_sales")], assignee_user_id=w["stakeholder"].user_id,
        domain_owner="Finance")
    first = await store.propose(session, grain, modeller, "one row per order", confidence=0.5)
    await store.comment(session, grain, stakeholder, "returns are lines, not orders")
    second = await store.propose(session, grain, _r(w["modeller"], "api_key"), "one row per order line",
                                 confidence=0.8)
    # Adding to what a blocking decision governs: removing would settle it.
    await store.change_elements(session, grain, modeller, [store.ElementRef(model, "fact_sales"),
                                                           store.ElementRef(model, "fact_sales", "line_no", 3)])
    await store.add_evidence(session, grain, modeller, "note", ref_text="Finance reports at line level")
    note = await store.add_evidence(session, grain, modeller, "document", ref_text="Workshop notes, 2026-12-10")
    await store.withdraw_evidence(session, grain, modeller, note.evidence_id)
    # Decided by the stakeholder in a workshop, recorded by the modeller;
    # rejected, re-decided, attested, signed off, and its change linked.
    await store.decide(session, grain, modeller, first.event_id, actor=_as_actor(w["stakeholder"]),
                       channel="workshop")
    await store.reject_attestation(session, grain, stakeholder, "I said lines")
    await store.decide(session, grain, modeller, second.event_id, actor=_as_actor(w["stakeholder"]),
                       channel="workshop")
    await store.attest(session, grain, stakeholder)
    await store.sign_off(session, grain, approver)
    await store.link_change(session, grain, modeller, model, 2)

    customer = await store.open_decision(session, w["ws"].workspace_id, "What is a customer?", modeller,
                                         origin="ai", elements=[store.ElementRef(model, "dim_customer")])
    await store.propose(session, customer, modeller, "a person", actor=store.Actor.ai())
    await store.change_assignee(session, customer, modeller, w["stakeholder"].user_id)
    await store.change_domain_owner(session, customer, modeller, "Sales")
    await store.change_blocking(session, customer, modeller, True)
    # Superseding a blocking decision settles it: the approver, who did not shape it.
    replacement = await store.supersede(session, customer, approver, "What is a customer, per Finance?")

    named = await store.open_decision(session, w["ws"].workspace_id, "What is a month?", modeller)
    proposal = await store.propose(session, named, modeller, "the posting month")
    await store.decide(session, named, modeller, proposal.event_id, actor=store.Actor.named("J. Ortiz, Finance"),
                       channel="email")

    await session.commit()
    return [grain, customer, replacement, named]


# --- One history -----------------------------------------------------------------


async def _check_rows_rederive(session: AsyncSession) -> int:
    """Every decision row, read by raw SQL, equals the fold of its events. The
    check, shared by the test and its negative control; returns how many."""
    rows = (await session.execute(text(
        "SELECT decision_id, question, status, blocking, origin, hypothesis, confidence, assignee_user_id, "
        "domain_owner, decided_event_id, superseded_by FROM decisions"))).mappings().all()
    for row in rows:
        decision_id = _id(row["decision_id"])
        assert decision_id is not None
        state = store.project(await store.events_of(session, decision_id))
        assert (state.question, state.status, state.blocking, state.origin, state.hypothesis, state.confidence,
                state.assignee_user_id, state.domain_owner, state.decided_event_id, state.superseded_by) == (
            row["question"], row["status"], bool(row["blocking"]), row["origin"], row["hypothesis"],
            row["confidence"], _id(row["assignee_user_id"]), row["domain_owner"], _id(row["decided_event_id"]),
            _id(row["superseded_by"])), f"decision {decision_id} differs from its events"
        links = (await session.execute(text(
            "SELECT model_id, entity_name, column_name, column_stable_id, relationship_ref "
            "FROM decision_elements WHERE decision_id = :d"), {"d": row["decision_id"]})).mappings().all()
        assert Counter((str(_id(e["model_id"])), e["entity_name"], e["column_name"], e["column_stable_id"],
                        e["relationship_ref"]) for e in links) == Counter(
            (e["model_id"], e["entity_name"], e["column_name"], e["column_stable_id"], e["relationship_ref"])
            for e in state.elements), f"decision {decision_id}'s elements differ from its events"
    return len(rows)


async def test_every_decision_row_is_rederived_from_its_events(session, world) -> None:
    await _every_kind(session, world)
    kinds = {k for (k,) in (await session.execute(text("SELECT DISTINCT kind FROM decision_events"))).all()}
    assert kinds == set(DECISION_EVENT_KINDS), f"fixture sanity: kinds not exercised {set(DECISION_EVENT_KINDS) - kinds}"
    assert await _check_rows_rederive(session) == 4


async def test_negative_control_a_row_changed_without_an_event_fails_the_check(session, world) -> None:
    await _every_kind(session, world)
    await session.execute(text("UPDATE decisions SET hypothesis = 'edited behind the ledger' "
                               "WHERE question = 'What is a month?'"))
    await session.commit()
    with pytest.raises(AssertionError, match="differs from its events"):
        await _check_rows_rederive(session)


async def test_events_are_read_in_the_order_they_were_appended(session, world) -> None:
    grain, *_ = await _every_kind(session, world)
    events = await store.events_of(session, grain.decision_id)
    assert [e.payload[store.SEQ] for e in events] == list(range(1, len(events) + 1))
    assert [e.kind for e in events][:3] == ["opened", "proposed", "commented"]
    assert events[-1].kind == "change_linked"


async def test_the_attestation_status_is_derived_from_the_events(session, world) -> None:
    grain, _, _, named = await _every_kind(session, world)
    assert store.attestation_status(await store.events_of(session, grain.decision_id),
                                    grain.decided_event_id) == "attested"
    assert store.attestation_status(await store.events_of(session, named.decision_id),
                                    named.decided_event_id) == "recorded"


# --- Decided means a person decided --------------------------------------------------

_NOT_HUMAN = (
    "SELECT d.decision_id FROM decisions d LEFT JOIN decision_events e ON e.event_id = d.decided_event_id "
    "WHERE d.decided_event_id IS NOT NULL AND (e.event_id IS NULL OR e.kind <> 'decided' "
    "OR e.actor_kind NOT IN ('person', 'named') OR e.decision_id <> d.decision_id)"
)


async def _check_decided_rows_are_human(session: AsyncSession) -> None:
    """The check, by raw SQL, shared by the test and its negative control."""
    decided = (await session.execute(text("SELECT count(*) FROM decisions WHERE status = 'decided'"))).scalar_one()
    assert decided > 0, "precondition: there are decided rows to check"
    offending = (await session.execute(text(_NOT_HUMAN))).all()
    assert not offending, f"decided without a human decided event: {offending}"


async def test_every_decided_row_points_at_a_human_decided_event(session, world) -> None:
    await _every_kind(session, world)
    await _check_decided_rows_are_human(session)


async def test_negative_control_a_row_decided_on_an_ai_proposal_fails_the_check(session, world) -> None:
    """Written past the store, as a defective writer would: the row's own CHECK
    accepts it (it names an event), and only the cross-table check sees it."""
    await _every_kind(session, world)
    ai_proposal = (await session.execute(select(DecisionEvent).where(
        DecisionEvent.actor_kind == "ai", DecisionEvent.kind == "proposed"))).scalar_one()
    session.add(Decision(workspace_id=world["ws"].workspace_id, question="forged", status="decided",
                         decided_event_id=ai_proposal.event_id, created_by_user_id=world["modeller"].user_id,
                         created_by_email=world["modeller"].email))
    await session.commit()
    with pytest.raises(AssertionError, match="decided without a human decided event"):
        await _check_decided_rows_are_human(session)


# --- The caller's transaction ---------------------------------------------------------


async def test_a_rolled_back_act_leaves_neither_its_event_nor_its_audit_event(session, world) -> None:
    decision = await store.open_decision(session, world["ws"].workspace_id, "Q", _r(world["modeller"]))
    await session.commit()
    decision_id = decision.decision_id
    before = (await session.execute(text("SELECT count(*) FROM audit_event"))).scalar_one()
    await store.propose(session, decision, _r(world["modeller"]), "H")
    in_flight = (await session.execute(text("SELECT count(*) FROM audit_event"))).scalar_one()
    assert in_flight == before + 1, "fixture sanity: the audit event is written in the same session"
    await session.rollback()
    assert (await session.execute(text("SELECT count(*) FROM audit_event"))).scalar_one() == before
    kinds = (await session.execute(select(DecisionEvent.kind).where(
        DecisionEvent.decision_id == decision_id))).scalars().all()
    assert list(kinds) == ["opened"]


async def test_each_act_writes_its_audit_event_with_the_recorder(session, world) -> None:
    decision = await store.open_decision(session, world["ws"].workspace_id, "Q", _r(world["modeller"]))
    await store.propose(session, decision, _r(world["modeller"]), "H")
    await session.commit()
    events = (await session.execute(select(AuditEvent).where(AuditEvent.resource_type == "decision"))).scalars()
    assert [(e.action, e.actor_user_id, e.workspace_id) for e in events] == [
        ("DECISION_OPENED", world["modeller"].user_id, world["ws"].workspace_id),
        ("DECISION_PROPOSED", world["modeller"].user_id, world["ws"].workspace_id)]


# --- What the store refuses -------------------------------------------------------------


async def _proposed(session: AsyncSession, w: dict[str, Any], **kw: Any) -> tuple[Decision, DecisionEvent]:
    decision = await store.open_decision(session, w["ws"].workspace_id, "Q", _r(w["modeller"]), **kw)
    return decision, await store.propose(session, decision, _r(w["modeller"]), "H")


async def test_deciding_needs_a_proposal(session, world) -> None:
    decision = await store.open_decision(session, world["ws"].workspace_id, "Q", _r(world["modeller"]))
    comment = await store.comment(session, decision, _r(world["modeller"]), "c")
    with pytest.raises(store.Refused, match="propose an answer first"):
        await store.decide(session, decision, _r(world["modeller"]), comment.event_id)
    await store.propose(session, decision, _r(world["modeller"]), "H")
    with pytest.raises(store.Refused, match="accepts a proposal"):
        await store.decide(session, decision, _r(world["modeller"]), comment.event_id)


async def test_the_ai_cannot_decide(session, world) -> None:
    decision, proposal = await _proposed(session, world, origin="ai")
    with pytest.raises(store.Refused, match="never decides"):
        await store.decide(session, decision, _r(world["modeller"]), proposal.event_id, actor=store.Actor.ai())
    assert decision.status == "proposed"


async def test_only_the_decided_event_s_actor_attests_or_rejects(session, world) -> None:
    decision, proposal = await _proposed(session, world)
    await store.decide(session, decision, _r(world["modeller"]), proposal.event_id,
                       actor=_as_actor(world["stakeholder"]), channel="workshop")
    for someone in ("modeller", "approver"):
        with pytest.raises(store.Refused, match="only the person recorded as deciding"):
            await store.attest(session, decision, _r(world[someone]))
        with pytest.raises(store.Refused, match="only the person recorded as deciding"):
            await store.reject_attestation(session, decision, _r(world[someone]))
    await store.attest(session, decision, _r(world["stakeholder"]))  # control: the actor can


async def test_a_named_actor_cannot_attest_at_all(session, world) -> None:
    decision, proposal = await _proposed(session, world)
    await store.decide(session, decision, _r(world["modeller"]), proposal.event_id,
                       actor=store.Actor.named("J. Ortiz"), channel="email")
    with pytest.raises(store.Refused, match="only the person recorded as deciding"):
        await store.attest(session, decision, _r(world["modeller"]))


async def test_recording_on_someone_s_behalf_names_the_channel(session, world) -> None:
    decision, proposal = await _proposed(session, world)
    with pytest.raises(store.Refused, match="name the channel"):
        await store.decide(session, decision, _r(world["modeller"]), proposal.event_id,
                           actor=_as_actor(world["stakeholder"]))
    event = await store.decide(session, decision, _r(world["modeller"]), proposal.event_id)
    assert (event.channel, event.attestation_status) == ("portal", "attested")  # self-entered


async def test_evidence_must_be_this_workspace_s_and_mutable_rows_carry_a_snapshot(session, world) -> None:
    decision = await store.open_decision(session, world["ws"].workspace_id, "Q", _r(world["modeller"]))
    with pytest.raises(store.NotFound, match="not in this workspace"):
        await store.add_evidence(session, decision, _r(world["modeller"]), "model_element",
                                 ref_id=world["foreign_model"].model_id, snapshot={"entity": "x"})
    with pytest.raises(store.Refused, match="include what was shown"):
        await store.add_evidence(session, decision, _r(world["modeller"]), "model_element",
                                 ref_id=world["model"].model_id)
    row = await store.add_evidence(session, decision, _r(world["modeller"]), "model_element",
                                   ref_id=world["model"].model_id, snapshot={"entity": "fact_sales"})
    assert row.snapshot == {"entity": "fact_sales"}


async def test_elements_and_assignees_must_be_this_workspace_s(session, world) -> None:
    with pytest.raises(store.Refused, match="not in this workspace"):
        await store.open_decision(session, world["ws"].workspace_id, "Q", _r(world["modeller"]),
                                  elements=[store.ElementRef(world["foreign_model"].model_id)])
    with pytest.raises(store.Refused, match="member of this workspace"):
        await store.open_decision(session, world["ws"].workspace_id, "Q", _r(world["modeller"]),
                                  assignee_user_id=world["outsider"].user_id)


async def test_a_superseded_decision_takes_no_further_change(session, world) -> None:
    decision = await store.open_decision(session, world["ws"].workspace_id, "Q", _r(world["modeller"]))
    await store.supersede(session, decision, _r(world["modeller"]), "Q2")
    for act in (lambda: store.propose(session, decision, _r(world["modeller"]), "H"),
                lambda: store.change_blocking(session, decision, _r(world["modeller"]), True),
                lambda: store.supersede(session, decision, _r(world["modeller"]), "Q3")):
        with pytest.raises(store.Refused, match="superseded"):
            await act()


async def test_a_blocking_decision_s_replacement_is_blocking(session, world) -> None:
    """Superseding never unblocks (owner decision). The non-blocking case is
    the control that blocking is copied, not always set."""
    blocking = await store.open_decision(session, world["ws"].workspace_id, "Q", _r(world["modeller"]),
                                         blocking=True, elements=[store.ElementRef(world["model"].model_id)])
    plain = await store.open_decision(session, world["ws"].workspace_id, "P", _r(world["modeller"]))
    assert (await store.supersede(session, blocking, _r(world["approver"]), "Q2")).blocking is True
    assert (await store.supersede(session, plain, _r(world["modeller"]), "P2")).blocking is False
    replacement = await session.get(Decision, blocking.superseded_by)
    assert replacement is not None
    assert [e.model_id for e in await store.elements_of(session, replacement.decision_id)] == [
        world["model"].model_id], "the replacement governs what the original governed"
