"""The decision ledger in the store: every change an event, in the caller's transaction.

The tables are migration 0032's. A decision's history is ``decision_events`` and nothing else. Every function
here that changes a decision appends the event that justifies the change and
its audit event, in the caller's session, and only then updates the
``decisions`` row, which is a projection of those events: :func:`project`
re-derives it from the events alone, and a test holds the two equal.

Every act on a decision that exists starts by locking its row
(:func:`app.services.separation.lock`), and judges what it reads after that:
two acts at once are taken one after the other, so neither is allowed by a
state the other has already changed, and each event has a place of its own in
the history.

The minimum role for each act is the route's (``route_policy.py``). Separation
of duties is enforced here, in the store, so no caller can skip it: every act
that settles a decision (signing it off, turning ``blocking`` off, superseding
a blocking decision, removing elements from one) asks
:func:`app.services.separation.check_settlement` under that lock, which owns the
excluded set, eligibility and the single-operator path. The store also refuses
what would make the record false or meaningless: deciding without a proposal,
an AI deciding, an attestation by anyone but the decided event's own actor,
and a change to a decision that is superseded.

The recorder is always the authenticated caller, passed in as a
:class:`Recorder`; never a body field.
"""

from __future__ import annotations

import datetime
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.metadata_store import (
    AuditEvent,
    DataModel,
    Decision,
    DecisionElement,
    DecisionEvent,
    DecisionEvidence,
    MappingDecision,
    ModelSuggestion,
    SeparationException,
    User,
    WorkspaceMember,
)
from app.services import separation


class NotFound(LookupError):
    """A decision, event or evidence row this workspace does not have."""


class Refused(ValueError):
    """An act the decision's state, or the record's meaning, does not allow."""


@dataclass(frozen=True)
class Recorder:
    """Who entered it: the authenticated caller, and through which credential."""

    user_id: uuid.UUID
    email: str
    credential: str = "bearer"
    api_key_id: uuid.UUID | None = None


@dataclass(frozen=True)
class Actor:
    """Who said it: a person with an account, a person named in text, or the AI."""

    kind: str
    user_id: uuid.UUID | None = None
    email: str | None = None
    name: str | None = None

    @staticmethod
    def person(user_id: uuid.UUID, email: str) -> Actor:
        return Actor("person", user_id=user_id, email=email)

    @staticmethod
    def named(name: str) -> Actor:
        return Actor("named", name=name)

    @staticmethod
    def ai() -> Actor:
        return Actor("ai")

    @staticmethod
    def of(recorder: Recorder) -> Actor:
        return Actor.person(recorder.user_id, recorder.email)


@dataclass(frozen=True)
class ElementRef:
    """A governed element. Only ``model_id``: the whole model."""

    model_id: uuid.UUID
    entity_name: str | None = None
    column_name: str | None = None
    column_stable_id: int | None = None
    relationship_ref: str | None = None

    def as_dict(self) -> dict[str, object]:
        return {"model_id": str(self.model_id), "entity_name": self.entity_name, "column_name": self.column_name,
                "column_stable_id": self.column_stable_id, "relationship_ref": self.relationship_ref}


# ---------------------------------------------------------------------------
# Writing: the one append path
# ---------------------------------------------------------------------------
_AUDIT_ACTION = {
    "opened": "DECISION_OPENED",
    "proposed": "DECISION_PROPOSED",
    "commented": "DECISION_COMMENTED",
    "decided": "DECISION_RECORDED",
    "attested": "DECISION_ATTESTED",
    "attestation_rejected": "DECISION_ATTESTATION_REJECTED",
    "signed_off": "DECISION_SIGNED_OFF",
    "blocking_changed": "DECISION_CHANGED",
    "assignee_changed": "DECISION_CHANGED",
    "elements_changed": "DECISION_CHANGED",
    "evidence_added": "DECISION_CHANGED",
    "evidence_withdrawn": "DECISION_CHANGED",
    "change_linked": "DECISION_CHANGED",
    "superseded": "DECISION_SUPERSEDED",
    "domain_owner_changed": "DECISION_CHANGED",
}


def _audit(session: AsyncSession, action: str, recorder: Recorder, workspace_id: uuid.UUID,
           resource_type: str, resource_id: uuid.UUID, detail: dict[str, object]) -> None:
    session.add(AuditEvent(action=action, outcome="SUCCESS", scope="workspace", actor_user_id=recorder.user_id,
                           actor_email=recorder.email, workspace_id=workspace_id, resource_type=resource_type,
                           resource_id=str(resource_id), detail=detail))


def _channel(actor: Actor, recorder: Recorder, channel: str | None) -> str:
    """``portal`` when the actor entered it themself; otherwise it must be named."""
    if channel is not None:
        return channel
    if actor.kind == "ai" or (actor.kind == "person" and actor.user_id == recorder.user_id):
        return "portal"
    raise Refused("recorded on someone else's behalf: name the channel they used "
                  "(workshop, email or imported_document)")


#: The payload key holding an event's position in its decision's history.
#: ``recorded_at`` is the transaction's time on PostgreSQL, so events written
#: in one transaction share it; this orders them.
SEQ = "seq"


async def _append(session: AsyncSession, decision: Decision, kind: str, recorder: Recorder, actor: Actor, *,
                  channel: str | None = None, payload: dict[str, object] | None = None,
                  refers_to: uuid.UUID | None = None, attestation_status: str | None = None,
                  occurred_on: datetime.date | None = None) -> DecisionEvent:
    if actor.kind == "ai" and kind not in ("opened", "proposed", "commented"):
        raise Refused("the AI proposes; it never decides, attests, signs off or changes a decision")
    await session.flush()  # every earlier event of this transaction is counted
    seq = (await session.execute(select(func.count()).select_from(DecisionEvent).where(
        DecisionEvent.decision_id == decision.decision_id))).scalar_one() + 1
    payload = {**(payload or {}), SEQ: seq}
    event = DecisionEvent(
        # Set here, not at flush, so the decision and later events can name it.
        event_id=uuid.uuid4(), workspace_id=decision.workspace_id, decision_id=decision.decision_id, kind=kind,
        refers_to_event_id=refers_to, actor_kind=actor.kind, actor_user_id=actor.user_id, actor_email=actor.email,
        actor_name=actor.name, recorder_user_id=recorder.user_id, recorder_email=recorder.email,
        credential=recorder.credential, api_key_id=recorder.api_key_id,
        channel=_channel(actor, recorder, channel), attestation_status=attestation_status,
        occurred_on=occurred_on, payload=payload)
    session.add(event)
    decision.updated_at = datetime.datetime.now(datetime.timezone.utc)
    _audit(session, _AUDIT_ACTION[kind], recorder, decision.workspace_id, "decision", decision.decision_id,
           {"event_id": str(event.event_id), "kind": kind, "actor_kind": actor.kind,
            "actor": str(actor.user_id) if actor.user_id else actor.name,
            "on_behalf": actor.kind != "person" or actor.user_id != recorder.user_id, "channel": event.channel})
    return event


# The state checks an act makes before it reads its own arguments. Each act
# calls its own, and so does the page's list of what may be done
# (`app.api.v1.offers`), so the two cannot disagree.
def check_live(decision: Decision) -> None:
    """For citing evidence and naming the domain owner."""
    if decision.status == "superseded":
        raise Refused("this decision is superseded; act on its replacement")


_live = check_live


def check_proposable(decision: Decision) -> None:
    _live(decision)
    if decision.status == "decided":
        raise Refused("this decision is decided; supersede it to change the answer")


def check_decidable(decision: Decision) -> None:
    check_proposable(decision)  # Decided already: a new proposal is no way forward.
    if decision.status != "proposed":
        raise Refused("only a proposed decision can be decided; propose an answer first")


async def _require_member(session: AsyncSession, workspace_id: uuid.UUID, user_id: uuid.UUID) -> None:
    found = (await session.execute(select(WorkspaceMember.user_id).where(
        WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user_id))).first()
    if found is None:
        raise Refused("the assignee must be a member of this workspace")


async def member_actor(session: AsyncSession, workspace_id: uuid.UUID, user_id: uuid.UUID) -> Actor:
    """A member of this workspace as the actor of something recorded for them.

    The email is read from their account, never taken from a request, so it is
    a snapshot of who they are rather than a claim about it.
    """
    row = (await session.execute(select(User.email).join(
        WorkspaceMember, WorkspaceMember.user_id == User.user_id).where(
        WorkspaceMember.workspace_id == workspace_id, User.user_id == user_id))).first()
    if row is None:
        raise Refused("the person named must be a member of this workspace")
    return Actor.person(user_id, row.email)


async def _check_elements(session: AsyncSession, workspace_id: uuid.UUID, elements: Sequence[ElementRef]) -> None:
    for element in elements:
        model = await session.get(DataModel, element.model_id)
        if model is None or model.workspace_id != workspace_id:
            raise Refused(f"model {element.model_id} is not in this workspace")
        if element.column_name is not None and element.entity_name is None:
            raise Refused("a governed column names its entity")


async def _set_elements(session: AsyncSession, decision: Decision, elements: Sequence[ElementRef],
                        existing: Iterable[DecisionElement] = ()) -> None:
    for row in existing:
        # The link table is mutable; the list as it stood is in the events.
        await session.delete(row)
    for element in elements:
        session.add(DecisionElement(decision_id=decision.decision_id, model_id=element.model_id,
                                    entity_name=element.entity_name, column_name=element.column_name,
                                    column_stable_id=element.column_stable_id,
                                    relationship_ref=element.relationship_ref))


async def elements_of(session: AsyncSession, decision_id: uuid.UUID) -> list[DecisionElement]:
    return list((await session.execute(select(DecisionElement).where(
        DecisionElement.decision_id == decision_id).order_by(DecisionElement.element_id))).scalars())


# ---------------------------------------------------------------------------
# Writing: the acts
# ---------------------------------------------------------------------------
async def open_decision(session: AsyncSession, workspace_id: uuid.UUID, question: str, recorder: Recorder, *,
                        actor: Actor | None = None, channel: str | None = None, blocking: bool = False,
                        origin: str = "person", elements: Sequence[ElementRef] = (),
                        assignee_user_id: uuid.UUID | None = None, domain_owner: str | None = None) -> Decision:
    """A new open question. ``origin = 'ai'`` records that the AI raised it."""
    actor = actor or (Actor.ai() if origin == "ai" else Actor.of(recorder))
    if not question.strip():
        raise Refused("a decision states its question")
    await _check_elements(session, workspace_id, elements)
    if assignee_user_id is not None:
        await _require_member(session, workspace_id, assignee_user_id)
    decision = Decision(decision_id=uuid.uuid4(), workspace_id=workspace_id, question=question, status="open",
                        blocking=blocking, origin=origin, assignee_user_id=assignee_user_id,
                        domain_owner=domain_owner, created_by_user_id=recorder.user_id,
                        created_by_email=recorder.email)
    session.add(decision)
    await session.flush()  # the elements reference the row
    await _set_elements(session, decision, elements)
    await _append(session, decision,"opened", recorder, actor, channel=channel, payload={
        "question": question, "blocking": blocking, "origin": origin,
        "assignee_user_id": str(assignee_user_id) if assignee_user_id else None, "domain_owner": domain_owner,
        "elements": [e.as_dict() for e in elements]})
    await session.flush()
    return decision


async def propose(session: AsyncSession, decision: Decision, recorder: Recorder, hypothesis: str, *,
                  confidence: float | None = None, actor: Actor | None = None,
                  channel: str | None = None) -> DecisionEvent:
    """A candidate answer. A decided decision is reopened only by rejecting its attestation."""
    decision = await separation.lock(session, decision)
    check_proposable(decision)
    if not hypothesis.strip():
        raise Refused("a proposal states its hypothesis")
    if confidence is not None and not 0 <= confidence <= 1:
        raise Refused("confidence is between 0 and 1")
    event = await _append(session, decision, "proposed", recorder, actor or Actor.of(recorder), channel=channel,
                    payload={"hypothesis": hypothesis, "confidence": confidence})
    decision.status, decision.hypothesis, decision.confidence = "proposed", hypothesis, confidence
    await session.flush()
    return event


async def comment(session: AsyncSession, decision: Decision, recorder: Recorder, text: str, *,
                  actor: Actor | None = None, channel: str | None = None) -> DecisionEvent:
    decision = await separation.lock(session, decision)
    if not text.strip():
        raise Refused("a comment says something")
    event = await _append(session, decision, "commented", recorder, actor or Actor.of(recorder), channel=channel,
                    payload={"text": text})
    await session.flush()
    return event


async def _event(session: AsyncSession, decision: Decision, event_id: uuid.UUID | None) -> DecisionEvent:
    event = await session.get(DecisionEvent, event_id) if event_id else None
    if event is None or event.decision_id != decision.decision_id:
        raise NotFound(f"event {event_id} is not one of this decision's")
    return event


async def decide(session: AsyncSession, decision: Decision, recorder: Recorder, accepts: uuid.UUID, *,
                 actor: Actor | None = None, channel: str | None = None,
                 occurred_on: datetime.date | None = None) -> DecisionEvent:
    """Record that ``actor`` decided, accepting one of this decision's proposals.

    Self-entered (the actor is the recorder) it is ``attested`` at once;
    recorded on someone else's behalf it is ``recorded`` until they attest.
    """
    decision = await separation.lock(session, decision)
    check_decidable(decision)
    actor = actor or Actor.of(recorder)
    proposal = await _event(session, decision, accepts)
    if proposal.kind != "proposed":
        raise Refused("a decision accepts a proposal: name a 'proposed' event")
    status = "attested" if actor.kind == "person" and actor.user_id == recorder.user_id else "recorded"
    elements = [ElementRef(e.model_id, e.entity_name, e.column_name, e.column_stable_id, e.relationship_ref)
                for e in await elements_of(session, decision.decision_id)]
    event = await _append(session, decision, "decided", recorder, actor, channel=channel, refers_to=proposal.event_id,
                    attestation_status=status, occurred_on=occurred_on, payload={
                        "hypothesis": proposal.payload.get("hypothesis"),
                        "confidence": proposal.payload.get("confidence"),
                        "elements": [e.as_dict() for e in elements]})
    decision.status, decision.decided_event_id = "decided", event.event_id
    decision.hypothesis, decision.confidence = proposal.payload.get("hypothesis"), proposal.payload.get("confidence")
    await session.flush()
    return event


async def _decided_event(session: AsyncSession, decision: Decision) -> DecisionEvent:
    if decision.status != "decided" or decision.decided_event_id is None:
        raise Refused("this decision is not decided")
    return await _event(session, decision, decision.decided_event_id)


async def attest(session: AsyncSession, decision: Decision, recorder: Recorder) -> DecisionEvent:
    """The decided event's own actor confirms it. Nobody attests for anyone else."""
    decision = await separation.lock(session, decision)
    decided = await _decided_event(session, decision)
    if decided.actor_kind != "person" or decided.actor_user_id != recorder.user_id:
        raise Refused("only the person recorded as deciding can attest it")
    event = await _append(session, decision, "attested", recorder, Actor.of(recorder), refers_to=decided.event_id,
                    attestation_status="attested")
    await session.flush()
    return event


async def reject_attestation(session: AsyncSession, decision: Decision, recorder: Recorder,
                             reason: str | None = None) -> DecisionEvent:
    """The actor says it is not what they decided: the decision is open again (proposed)."""
    decision = await separation.lock(session, decision)
    decided = await _decided_event(session, decision)
    if decided.actor_kind != "person" or decided.actor_user_id != recorder.user_id:
        raise Refused("only the person recorded as deciding can reject it")
    event = await _append(session, decision, "attestation_rejected", recorder, Actor.of(recorder),
                    refers_to=decided.event_id, attestation_status="rejected", payload={"reason": reason})
    decision.status, decision.decided_event_id = "proposed", None
    await session.flush()
    return event


async def _check(session: AsyncSession, decision: Decision, settler_id: uuid.UUID,
                 single_operator_exception: bool) -> separation.Settlement:
    """Separation of duties on a decision already locked; events read now, after the lock.

    Every settlement-class act calls it here, in the store, so no route can
    settle a decision without the check.

    ``separation.check_settlement`` is looked up on its module at each call,
    so a test that replaces it sees the refusal disappear: the check is
    shown to be what refuses.
    """
    return await separation.check_settlement(
        session, decision, await events_of(session, decision.decision_id), settler_id,
        single_operator_exception=single_operator_exception)


async def _record_exception(session: AsyncSession, decision: Decision, recorder: Recorder,
                            settlement: separation.Settlement, event: DecisionEvent) -> None:
    if settlement.exception:
        await record_exception(session, recorder, decision.workspace_id, "decision", decision.decision_id,
                               event.event_id, settlement.excluded, {"members": settlement.members})


async def check_sign_off(session: AsyncSession, decision: Decision, settler_id: uuid.UUID, *,
                         single_operator_exception: bool = False) -> tuple[DecisionEvent, separation.Settlement]:
    """The decided event ``settler_id`` may sign off, and how, or raise.

    A second sign-off of the same decided event is refused, naming the first,
    with one exception: a decision signed off under a single-operator
    exception may still be signed off normally by someone eligible, and only
    that counts as a normal sign-off.
    """
    decided = await _decided_event(session, decision)
    for prior in await events_of(session, decision.decision_id):
        normal = not (prior.payload or {}).get("single_operator_exception")
        if prior.kind == "signed_off" and prior.refers_to_event_id == decided.event_id and (
                single_operator_exception or normal):
            raise Refused(f"already signed off by {prior.recorder_email} (event {prior.event_id})")
    return decided, await _check(session, decision, settler_id, single_operator_exception)


async def sign_off(session: AsyncSession, decision: Decision, recorder: Recorder, *,
                   single_operator_exception: bool = False) -> DecisionEvent:
    """An approver outside the excluded set signs the decided event off
    (:func:`check_sign_off`, under the decision's lock)."""
    decision = await separation.lock(session, decision)
    decided, settlement = await check_sign_off(session, decision, recorder.user_id,
                                               single_operator_exception=single_operator_exception)
    event = await _append(session, decision, "signed_off", recorder, Actor.of(recorder), refers_to=decided.event_id,
                          payload={"single_operator_exception": settlement.exception})
    await _record_exception(session, decision, recorder, settlement, event)
    await session.flush()
    return event


async def change_blocking(session: AsyncSession, decision: Decision, recorder: Recorder,
                          blocking: bool) -> DecisionEvent:
    """Make a decision blocking. Turning blocking off settles it: :func:`unblock`."""
    decision = await separation.lock(session, decision)
    _live(decision)
    if not blocking:
        raise Refused("turning blocking off settles the decision: an approver outside its excluded set unblocks it")
    if decision.blocking:
        raise Refused("blocking is already True")
    event = await _append(session, decision, "blocking_changed", recorder, Actor.of(recorder),
                          payload={"blocking": True})
    decision.blocking = True
    await session.flush()
    return event


async def unblock(session: AsyncSession, decision: Decision, recorder: Recorder, *,
                  single_operator_exception: bool = False) -> DecisionEvent:
    """Turn ``blocking`` off: settlement-class, so separation of duties applies."""
    decision = await separation.lock(session, decision)
    _live(decision)
    settlement = await _check(session, decision, recorder.user_id, single_operator_exception)
    if not decision.blocking:
        raise Refused("this decision is not blocking")
    event = await _append(session, decision, "blocking_changed", recorder, Actor.of(recorder),
                          payload={"blocking": False, "single_operator_exception": settlement.exception})
    decision.blocking = False
    await _record_exception(session, decision, recorder, settlement, event)
    await session.flush()
    return event


async def change_assignee(session: AsyncSession, decision: Decision, recorder: Recorder,
                          assignee_user_id: uuid.UUID | None) -> DecisionEvent:
    decision = await separation.lock(session, decision)
    _live(decision)
    if assignee_user_id is not None:
        await _require_member(session, decision.workspace_id, assignee_user_id)
    event = await _append(session, decision, "assignee_changed", recorder, Actor.of(recorder),
                    payload={"assignee_user_id": str(assignee_user_id) if assignee_user_id else None})
    decision.assignee_user_id = assignee_user_id
    await session.flush()
    return event


async def change_domain_owner(session: AsyncSession, decision: Decision, recorder: Recorder,
                              domain_owner: str | None) -> DecisionEvent:
    """Name the domain that owns the question, or nobody. It settles nothing:
    it moves the decision between groups on the workshop agenda."""
    decision = await separation.lock(session, decision)
    _live(decision)
    if domain_owner is not None and not domain_owner.strip():
        raise Refused("name the domain owner, or clear it with null")
    if decision.domain_owner == domain_owner:
        raise Refused(f"the domain owner is already {domain_owner!r}")
    event = await _append(session, decision, "domain_owner_changed", recorder, Actor.of(recorder),
                          payload={"domain_owner": domain_owner})
    decision.domain_owner = domain_owner
    await session.flush()
    return event


def _key(element: ElementRef) -> tuple[object, ...]:
    return (element.model_id, element.entity_name, element.column_name, element.column_stable_id,
            element.relationship_ref)


async def _current_elements(session: AsyncSession, decision: Decision) -> list[ElementRef]:
    return [ElementRef(e.model_id, e.entity_name, e.column_name, e.column_stable_id, e.relationship_ref)
            for e in await elements_of(session, decision.decision_id)]


async def change_elements(session: AsyncSession, decision: Decision, recorder: Recorder,
                          elements: Sequence[ElementRef]) -> DecisionEvent:
    """Replace the governed elements; the event carries the whole new list.

    Removing an element from a blocking decision narrows what it blocks, so
    it settles part of it: that goes through :func:`remove_elements`.
    """
    decision = await separation.lock(session, decision)
    _live(decision)
    if decision.blocking:
        kept = {_key(e) for e in elements}
        if any(_key(e) not in kept for e in await _current_elements(session, decision)):
            raise Refused("removing elements from a blocking decision settles part of it: an approver outside "
                          "its excluded set removes them")
    return await _replace_elements(session, decision, recorder, elements)


async def remove_elements(session: AsyncSession, decision: Decision, recorder: Recorder,
                          remove: Sequence[ElementRef], *, single_operator_exception: bool = False) -> DecisionEvent:
    """Stop governing ``remove``. On a blocking decision this is settlement-class."""
    decision = await separation.lock(session, decision)
    _live(decision)
    settlement = separation.Settlement(exception=False)
    if decision.blocking:
        settlement = await _check(session, decision, recorder.user_id, single_operator_exception)
    current =await _current_elements(session, decision)
    gone = {_key(e) for e in remove}
    missing = gone - {_key(e) for e in current}
    if missing or not gone:
        raise Refused("name elements this decision governs" if missing else "name the elements to remove")
    event = await _replace_elements(session, decision, recorder, [e for e in current if _key(e) not in gone],
                                    extra={"single_operator_exception": settlement.exception})
    await _record_exception(session, decision, recorder, settlement, event)
    await session.flush()
    return event


async def _replace_elements(session: AsyncSession, decision: Decision, recorder: Recorder,
                            elements: Sequence[ElementRef], *, extra: dict[str, object] | None = None
                            ) -> DecisionEvent:
    await _check_elements(session, decision.workspace_id, elements)
    await _set_elements(session, decision, elements, await elements_of(session, decision.decision_id))
    event = await _append(session, decision, "elements_changed", recorder, Actor.of(recorder),
                          payload={**(extra or {}), "elements": [e.as_dict() for e in elements]})
    await session.flush()
    return event


async def _evidence_workspace(session: AsyncSession, kind: str, ref_id: uuid.UUID) -> uuid.UUID | None:
    if kind == "mapping_decision":
        row = await session.get(MappingDecision, ref_id)
        return row.workspace_id if row else None
    if kind == "audit_event":
        audit = await session.get(AuditEvent, ref_id)
        return audit.workspace_id if audit else None
    if kind == "model_suggestion":
        suggestion = await session.get(ModelSuggestion, ref_id)
        model = await session.get(DataModel, suggestion.model_id) if suggestion else None
        return model.workspace_id if model else None
    if kind == "model_element":
        model = await session.get(DataModel, ref_id)
        return model.workspace_id if model else None
    raise Refused(f"unknown evidence kind {kind!r}")


async def add_evidence(session: AsyncSession, decision: Decision, recorder: Recorder, kind: str, *,
                       ref_id: uuid.UUID | None = None, ref_text: str | None = None,
                       snapshot: dict[str, object] | None = None) -> DecisionEvidence:
    """Cite a row by id (with a snapshot if the row is mutable), or a document or note by its text."""
    decision = await separation.lock(session, decision)
    _live(decision)
    if kind in ("document", "note"):
        if not ref_text or not ref_text.strip():
            raise Refused(f"a {kind} is cited by its text")
        ref_id, snapshot = None, None
    else:
        if ref_id is None:
            raise Refused(f"a {kind} is cited by its id")
        if await _evidence_workspace(session, kind, ref_id) != decision.workspace_id:
            raise NotFound(f"{kind} {ref_id} is not in this workspace")
        if kind in ("model_suggestion", "model_element") and not snapshot:
            raise Refused(f"a {kind} can change after it is cited: include what was shown")
        if kind not in ("model_suggestion", "model_element"):
            snapshot = None
    row = DecisionEvidence(evidence_id=uuid.uuid4(), workspace_id=decision.workspace_id,
                           decision_id=decision.decision_id, kind=kind, ref_id=ref_id, ref_text=ref_text,
                           snapshot=snapshot, added_by_user_id=recorder.user_id, added_by_email=recorder.email)
    session.add(row)
    await _append(session, decision,"evidence_added", recorder, Actor.of(recorder),
            payload={"evidence_id": str(row.evidence_id), "kind": kind})
    await session.flush()
    return row


async def withdraw_evidence(session: AsyncSession, decision: Decision, recorder: Recorder,
                            evidence_id: uuid.UUID) -> DecisionEvent:
    decision = await separation.lock(session, decision)
    _live(decision)
    row = await session.get(DecisionEvidence, evidence_id)
    if row is None or row.decision_id != decision.decision_id:
        raise NotFound(f"evidence {evidence_id} is not this decision's")
    if evidence_id in withdrawn_evidence(await events_of(session, decision.decision_id)):
        raise Refused("that evidence is already withdrawn")
    event = await _append(session, decision, "evidence_withdrawn", recorder, Actor.of(recorder),
                    payload={"evidence_id": str(evidence_id)})
    await session.flush()
    return event


async def link_change(session: AsyncSession, decision: Decision, recorder: Recorder, model_id: uuid.UUID,
                      version: int) -> DecisionEvent:
    """The model version a decided change landed in."""
    decision = await separation.lock(session, decision)
    model = await session.get(DataModel, model_id)
    if model is None or model.workspace_id != decision.workspace_id:
        raise Refused(f"model {model_id} is not in this workspace")
    event = await _append(session, decision, "change_linked", recorder, Actor.of(recorder),
                    payload={"model_id": str(model_id), "version": version})
    await session.flush()
    return event


async def supersede(session: AsyncSession, decision: Decision, recorder: Recorder, question: str, *,
                    elements: Sequence[ElementRef] | None = None,
                    single_operator_exception: bool = False) -> Decision:
    """Replace a decision with a new open one. A blocking decision's
    replacement is blocking too (owner decision, 2026-12-16), so superseding can
    never be used to unblock an export.

    Superseding a blocking decision settles it, so separation of duties
    applies to it here, whichever route calls this.
    """
    decision = await separation.lock(session, decision)
    _live(decision)
    settlement = separation.Settlement(exception=False)
    if decision.blocking:
        settlement = await _check(session, decision, recorder.user_id, single_operator_exception)
    if elements is None:
        elements = await _current_elements(session, decision)
    replacement = await open_decision(session, decision.workspace_id, question, recorder,
                                      blocking=decision.blocking, elements=elements,
                                      assignee_user_id=decision.assignee_user_id, domain_owner=decision.domain_owner)
    event = await _append(session, decision, "superseded", recorder, Actor.of(recorder),
                          payload={"replacement": str(replacement.decision_id),
                                   "single_operator_exception": settlement.exception})
    decision.status, decision.superseded_by = "superseded", replacement.decision_id
    await _record_exception(session, decision, recorder, settlement, event)
    await session.flush()
    return replacement


async def record_exception(session: AsyncSession, recorder: Recorder, workspace_id: uuid.UUID, subject_kind: str,
                           subject_id: uuid.UUID, approval_ref: uuid.UUID, excluded: dict[str, object],
                           members_snapshot: dict[str, object]) -> SeparationException:
    """Record a single-operator exception. :func:`separation.check_settlement`
    has established that nobody else was eligible; the CHECK refuses any other
    count."""
    row = SeparationException(exception_id=uuid.uuid4(), workspace_id=workspace_id, subject_kind=subject_kind,
                              subject_id=subject_id, approval_ref=approval_ref, approver_user_id=recorder.user_id,
                              approver_email=recorder.email, excluded=excluded, eligible_count=0,
                              members_snapshot=members_snapshot)
    session.add(row)
    _audit(session, "SEPARATION_EXCEPTION_RECORDED", recorder, workspace_id, subject_kind, subject_id,
           {"exception_id": str(row.exception_id), "approval_ref": str(approval_ref)})
    await session.flush()
    return row


# ---------------------------------------------------------------------------
# Reading: the history, and the projection re-derived from it
# ---------------------------------------------------------------------------
async def events_of(session: AsyncSession, decision_id: uuid.UUID) -> list[DecisionEvent]:
    """In the order they were appended (their :data:`SEQ`)."""
    rows = (await session.execute(select(DecisionEvent).where(DecisionEvent.decision_id == decision_id))).scalars()
    return sorted(rows, key=_order)


def _order(event: DecisionEvent) -> int:
    return int(event.payload[SEQ])


@dataclass
class Projection:
    """A decision's current state, from its events alone."""

    question: str | None = None
    status: str | None = None
    blocking: bool = False
    origin: str | None = None
    hypothesis: str | None = None
    confidence: float | None = None
    assignee_user_id: uuid.UUID | None = None
    domain_owner: str | None = None
    decided_event_id: uuid.UUID | None = None
    superseded_by: uuid.UUID | None = None
    elements: list[dict[str, object]] = field(default_factory=list)


def _uuid(value: object) -> uuid.UUID | None:
    return uuid.UUID(str(value)) if value else None


def project(events: Sequence[DecisionEvent]) -> Projection:
    """Fold a decision's events into its current state."""
    state = Projection()
    for event in events:
        p = event.payload or {}
        if event.kind == "opened":
            state.question, state.status, state.blocking = p["question"], "open", bool(p["blocking"])
            state.origin, state.domain_owner = p["origin"], p.get("domain_owner")
            state.assignee_user_id, state.elements = _uuid(p.get("assignee_user_id")), list(p.get("elements", []))
        elif event.kind == "proposed":
            state.status, state.hypothesis, state.confidence = "proposed", p["hypothesis"], p.get("confidence")
        elif event.kind == "decided":
            state.status, state.decided_event_id = "decided", event.event_id
            state.hypothesis, state.confidence = p.get("hypothesis"), p.get("confidence")
        elif event.kind == "attestation_rejected":
            state.status, state.decided_event_id = "proposed", None
        elif event.kind == "blocking_changed":
            state.blocking = bool(p["blocking"])
        elif event.kind == "assignee_changed":
            state.assignee_user_id = _uuid(p.get("assignee_user_id"))
        elif event.kind == "domain_owner_changed":
            state.domain_owner = p.get("domain_owner")
        elif event.kind == "elements_changed":
            state.elements = list(p.get("elements", []))
        elif event.kind == "superseded":
            state.status, state.superseded_by = "superseded", _uuid(p.get("replacement"))
    return state


def attestation_status(events: Sequence[DecisionEvent], decided_event_id: uuid.UUID | None) -> str | None:
    """Derived, never stored: the latest attestation or rejection of the
    decided event, else that event's own status."""
    status = None
    for event in events:
        is_attestation = event.kind in ("attested", "attestation_rejected")
        if event.event_id == decided_event_id or (event.refers_to_event_id == decided_event_id and is_attestation):
            status = event.attestation_status
    return status


def withdrawn_evidence(events: Sequence[DecisionEvent]) -> set[uuid.UUID]:
    return {uuid.UUID(str(e.payload["evidence_id"])) for e in events if e.kind == "evidence_withdrawn"}
