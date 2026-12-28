"""Separation of duties: who may settle a blocking decision.

A decision is *recorded* by anyone with MEMBER, and the record says honestly
who said what. It counts as *settled* only when someone outside its excluded
set settles it: by signing it off, turning ``blocking`` off, superseding it, or
removing elements it governs. Those acts call :func:`check_settlement` first.

**People, not credentials.** Everyone is compared by ``users.user_id``. A
bearer token, a federated token and an API key of the same person are one
person, and emails are never compared (they change, and are reused).

**The excluded set.**

* For a decided decision: the actor and the recorder of the proposal the
  decision accepts, and the recorder of the decision.
* For a decision not yet decided: the person actors and recorders of its
  ``opened`` event and of every ``proposed`` event, so nobody who raised the
  question or proposed an answer can unblock, supersede or narrow it.
* For a mapping document's approval: its creator, and everyone who made a
  content decision on it (accepted, edited, authored, declared unmapped,
  changed or removed an entry). Rejecting a proposal shapes nothing.

The role ladder is not separation of duties: an OWNER in the excluded set is
refused like anyone else.

**The single-operator path.** When nobody outside the excluded set is
eligible (an active member at APPROVER or above), a settler may ask for an
exception explicitly. It is refused, with the count, while anyone eligible
exists, and when granted it is recorded in ``separation_exceptions`` with the
excluded set and a snapshot of the members, and never becomes a normal
settlement later.

**Concurrency.** :func:`lock` takes a row lock on the decision and re-reads it,
so two settlements of one decision cannot both see it unsettled. On SQLite,
which has no row locks, it only re-reads.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.metadata_store import (
    WORKSPACE_ROLES,
    Decision,
    DecisionEvent,
    MappingDecision,
    MappingDocument,
    User,
    WorkspaceMember,
)

if TYPE_CHECKING:  # decision_store imports this module
    from app.services.decision_store import Projection

#: APPROVER and every role above it (``WORKSPACE_ROLES`` runs highest first).
SETTLING_ROLES = WORKSPACE_ROLES[: WORKSPACE_ROLES.index("APPROVER") + 1]

#: The mapping decisions that shape a document's content.
CONTENT_DECISIONS = ("accepted", "edited", "authored", "declared_unmapped", "changed", "removed")


class Separated(PermissionError):
    """The settler is in the decision's excluded set."""


class Conflict(ValueError):
    """A single-operator exception asked for while someone else is eligible."""


@dataclass(frozen=True)
class Settlement:
    """What :func:`check_settlement` allowed, and what to record if it is an exception."""

    exception: bool
    excluded: dict[str, object] = field(default_factory=dict)
    members: list[dict[str, object]] = field(default_factory=list)


async def lock(session: AsyncSession, decision: Decision) -> Decision:
    """Lock the decision's row and read it again, for the rest of the transaction."""
    await session.flush()
    locked = (await session.execute(
        select(Decision).where(Decision.decision_id == decision.decision_id)
        .with_for_update().execution_options(populate_existing=True))).scalar_one()
    return locked


def excluded_for_decision(decision: Decision | Projection, events: Sequence[DecisionEvent]) -> dict[uuid.UUID, list[str]]:
    """Each excluded person, with why. ``events`` are the decision's, in order."""
    excluded: dict[uuid.UUID, list[str]] = {}

    def add(user_id: uuid.UUID | None, why: str) -> None:
        if user_id is not None:
            excluded.setdefault(user_id, []).append(why)

    by_id = {e.event_id: e for e in events}
    decided = by_id.get(decision.decided_event_id) if decision.decided_event_id else None
    if decision.status == "decided" and decided is not None:
        proposal = by_id.get(decided.refers_to_event_id) if decided.refers_to_event_id else None
        if proposal is not None:
            add(proposal.actor_user_id, "proposed the answer decided")
            add(proposal.recorder_user_id, "recorded the proposal decided")
        add(decided.recorder_user_id, "recorded the decision")
        return excluded
    for event in events:
        if event.kind in ("opened", "proposed"):
            add(event.actor_user_id, f"{event.kind} it")
            add(event.recorder_user_id, f"recorded its {event.kind} event")
    return excluded


def excluded_for_mapping_document(document: MappingDocument,
                                  decisions: Sequence[MappingDecision]) -> dict[uuid.UUID, list[str]]:
    """Each excluded person, with why: the creator and every content decider.
    Each reason is listed once per person, in the order first met."""
    excluded: dict[uuid.UUID, list[str]] = {}

    def add(user_id: uuid.UUID | None, why: str) -> None:
        if user_id is not None and why not in excluded.setdefault(user_id, []):
            excluded[user_id].append(why)

    add(document.created_by_user_id, "created the document")
    for decision in decisions:
        if decision.decision in CONTENT_DECISIONS:
            add(decision.decided_by_user_id, f"made a content decision ({decision.decision})")
    return excluded


async def _members(session: AsyncSession, workspace_id: uuid.UUID) -> list[dict[str, object]]:
    rows = (await session.execute(
        select(User.user_id, User.email, User.is_active, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.user_id == User.user_id)
        .where(WorkspaceMember.workspace_id == workspace_id)
        .order_by(User.email))).all()
    return [{"user_id": str(r.user_id), "email": r.email, "role": r.role, "is_active": bool(r.is_active)}
            for r in rows]


def eligible(members: Sequence[dict[str, object]], excluded: dict[uuid.UUID, list[str]]) -> list[dict[str, object]]:
    """Active members at APPROVER or above, outside the excluded set."""
    out = {str(u) for u in excluded}
    return [m for m in members if m["is_active"] and m["role"] in SETTLING_ROLES and m["user_id"] not in out]


async def check_settlement(session: AsyncSession, decision: Decision, events: Sequence[DecisionEvent],
                           settler_id: uuid.UUID, *, single_operator_exception: bool = False) -> Settlement:
    """Allow ``settler_id`` to settle ``decision``, or raise.

    The caller has locked the decision (:func:`lock`) and read ``events``
    after the lock. Raises :class:`Separated` when the settler is excluded and
    no exception was asked for, and :class:`Conflict` when an exception was
    asked for while anyone else is eligible.
    """
    return await _check(session, decision.workspace_id, excluded_for_decision(decision, events), settler_id,
                        single_operator_exception, noun="decision", verb="settle")


async def check_mapping_approval(session: AsyncSession, document: MappingDocument,
                                 decisions: Sequence[MappingDecision], approver_id: uuid.UUID, *,
                                 single_operator_exception: bool = False) -> Settlement:
    """Allow ``approver_id`` to approve ``document``, or raise, as
    :func:`check_settlement` does for a decision. The caller has locked the
    document and read ``decisions`` after the lock."""
    return await _check(session, document.workspace_id, excluded_for_mapping_document(document, decisions),
                        approver_id, single_operator_exception, noun="mapping document", verb="approve")


async def _check(session: AsyncSession, workspace_id: uuid.UUID, excluded: dict[uuid.UUID, list[str]],
                 settler_id: uuid.UUID, single_operator_exception: bool, *, noun: str, verb: str) -> Settlement:
    """The one eligibility rule, for any subject and its excluded set."""
    members = await _members(session, workspace_id)
    if single_operator_exception:
        if settler_id not in excluded:
            raise Conflict(f"you are outside this {noun}'s excluded set: {verb} it without an exception")
        others = eligible(members, excluded)
        if others:
            raise Conflict(f"{len(others)} other eligible approver{'' if len(others) == 1 else 's'} can {verb} "
                           "this; a single-operator exception applies only when nobody else can")
        return Settlement(exception=True, excluded={str(k): v for k, v in excluded.items()}, members=members)
    if settler_id in excluded:
        reasons = "; ".join(excluded[settler_id])
        count = len(eligible(members, excluded))
        raise Separated(f"you cannot {verb} a {noun} you shaped ({reasons}): {count} other eligible "
                        f"approver{'' if count == 1 else 's'} can")
    return Settlement(exception=False)


def settlement_of(decision: Decision | Projection, events: Sequence[DecisionEvent]) -> str | None:
    """How a decided decision is settled now, or None.

    ``attestation``: its actor attested it and is outside the excluded set.
    ``sign_off``: someone outside the excluded set signed it off.
    ``single_operator_exception``: signed off under a recorded exception.
    A sign-off or attestation of an earlier decided event does not count.
    """
    if decision.status != "decided" or decision.decided_event_id is None:
        return None
    excluded = excluded_for_decision(decision, events)
    current = decision.decided_event_id
    how: str | None = None
    for event in events:
        if event.refers_to_event_id != current:
            continue
        if event.kind == "signed_off":
            if (event.payload or {}).get("single_operator_exception"):
                how = how or "single_operator_exception"
            elif event.recorder_user_id not in excluded:
                return "sign_off"
    decided = next((e for e in events if e.event_id == current), None)
    status = None
    for event in events:
        if event.event_id == current or (event.refers_to_event_id == current
                                          and event.kind in ("attested", "attestation_rejected")):
            status = event.attestation_status
    if decided is not None and status == "attested" and decided.actor_user_id is not None \
            and decided.actor_user_id not in excluded:
        return "attestation"
    return how
