"""Whether a model's current version carries a recorded sign-off.

Approval is not a state on the model. `POST /model/{id}/approve` writes a
`MODEL_APPROVED` audit event naming the approver and the version they signed,
and nothing else (Sprint 6.5: deliberately not a workflow). So "approved" is
derived: a successful `MODEL_APPROVED` event exists for this model at its
current `version_number`. Any edit bumps the version, so an approval covers
exactly what was signed and lapses when the graph changes.

This is the one definition (owner decision, Sprint 7 Step 2). Every caller that
needs to know uses :func:`is_current_version_approved`; none re-derives it.

:func:`export_state` composes it with the decision ledger into the label every
export carries (``app.services.export_label``).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.metadata_store import (
    AuditEvent,
    DataModel,
    Decision,
    DecisionElement,
    DecisionEvent,
)
from app.services import decision_store, separation
from app.services.export_label import DecisionLine, ExportApproval, flatten


async def is_current_version_approved(session: AsyncSession, model: DataModel) -> bool:
    """True if a successful approval was recorded for ``model``'s current version."""
    details = (
        await session.execute(
            select(AuditEvent.detail).where(
                AuditEvent.action == "MODEL_APPROVED",
                AuditEvent.outcome == "SUCCESS",
                AuditEvent.resource_type == "model",
                AuditEvent.resource_id == str(model.model_id),
            )
        )
    ).scalars()
    return any(
        isinstance(detail, dict) and detail.get("version") == model.version_number
        for detail in details
    )


async def export_state(session: AsyncSession, model: DataModel) -> ExportApproval:
    """What every export of ``model`` says about its standing.

    Composed with :func:`is_current_version_approved`, never beside it: final
    needs that approval *and* no open blocking decision governing the model.
    Every export reads this; none re-derives any part of it.
    """
    open_blocking, single_operator = await governing_decisions(session, model.model_id)
    return ExportApproval(approved=await is_current_version_approved(session, model),
                          version=model.version_number, open_blocking=open_blocking,
                          single_operator=single_operator)


_STATE = {"open": "open", "proposed": "proposed", "decided": "decided, awaiting sign-off"}


async def governing_decisions(
    session: AsyncSession, model_id: uuid.UUID
) -> tuple[tuple[DecisionLine, ...], tuple[DecisionLine, ...]]:
    """The model's open blocking decisions, and those settled by a single-operator exception.

    A decision governs the model when one of its elements names it; a
    superseded decision does not, its replacement does. A blocking decision is
    open until it is settled (``separation.settlement_of``), so one decided but
    not yet signed off is open. A decision counts as settled by a
    single-operator exception when its sign-off is one, or when blocking was
    turned off under one. Listed in the order they were opened.
    """
    governed = select(DecisionElement.decision_id).where(DecisionElement.model_id == model_id)
    decisions = (await session.execute(
        select(Decision).where(Decision.decision_id.in_(governed), Decision.status != "superseded")
        .order_by(Decision.created_at, Decision.decision_id))).scalars().all()
    open_blocking: list[DecisionLine] = []
    single_operator: list[DecisionLine] = []
    for decision in decisions:
        events = await decision_store.events_of(session, decision.decision_id)
        settled_by = separation.settlement_of(decision, events)
        title = flatten(decision.question)
        if decision.blocking and settled_by is None:
            open_blocking.append(DecisionLine(decision.decision_id, title, _STATE[decision.status], None))
        elif settled_by == "single_operator_exception" or (
                not decision.blocking and _unblocked_by_exception(events)):
            single_operator.append(DecisionLine(decision.decision_id, title, "settled",
                                                "single_operator_exception"))
    return tuple(open_blocking), tuple(single_operator)


def _unblocked_by_exception(events: Sequence[DecisionEvent]) -> bool:
    changes = [e for e in events if e.kind == "blocking_changed"]
    return bool(changes) and bool((changes[-1].payload or {}).get("single_operator_exception"))
