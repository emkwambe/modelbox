"""The decision ledger over the API.

Every route records through :mod:`app.services.decision_store`, which appends
the event and its audit event in the request's session; the session commits
both or neither.

**Roles** (``route_policy.py``): reading is VIEWER. Opening, proposing,
commenting, deciding, citing evidence, reassigning, naming the domain owner,
linking a change and superseding a non-blocking decision are MEMBER. Attesting and rejecting are
VIEWER, because only the person recorded as deciding may do either, and that
person may hold no more than VIEWER; the store refuses anyone else.

**API keys** may open, propose, comment and cite evidence, which add to a
record without settling it. Every other write needs a person signed in
(:func:`~app.api.v1.dependencies.require_person_signed_in`).

**Not here yet:** signing off, turning blocking off, superseding a blocking
decision and removing its elements. Those settle a blocking decision, so they
need the second-person check that comes with them; until then a blocking
decision cannot be superseded through this API.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select

from app.api.v1.dependencies import (
    CurrentUserDep,
    SessionDep,
    principal_of,
    require_person_signed_in,
    require_resource_role,
)
from app.models.metadata_store import (
    Decision,
    DecisionElement,
    DecisionEvent,
    DecisionEvidence,
    Workspace,
)
from app.schemas.decision import (
    ActorSpec,
    AssigneeRequest,
    ChangeLinkRequest,
    CommentRequest,
    DecideRequest,
    DecisionDetail,
    DecisionsResponse,
    DecisionView,
    DomainOwnerRequest,
    ElementSpec,
    ElementView,
    EventView,
    EvidenceRequest,
    EvidenceView,
    OpenRequest,
    ProposeRequest,
    RejectRequest,
    SupersedeRequest,
)
from app.services import decision_store as store

router = APIRouter(tags=["decisions"])

WorkspaceViewer = Annotated[Workspace, Depends(require_resource_role("VIEWER", Workspace, "workspace_id", "path"))]
WorkspaceMemberDep = Annotated[Workspace, Depends(require_resource_role("MEMBER", Workspace, "workspace_id", "path"))]
DecisionViewer = Annotated[Decision, Depends(require_resource_role("VIEWER", Decision, "decision_id", "path"))]
DecisionMember = Annotated[Decision, Depends(require_resource_role("MEMBER", Decision, "decision_id", "path"))]
Person = [Depends(require_person_signed_in)]


def _recorder(request: Request, user: CurrentUserDep) -> store.Recorder:
    """The signed-in caller, and the credential they used."""
    principal = principal_of(request)
    if principal is not None and principal.is_api_key:
        return store.Recorder(user.user_id, user.email, credential="api_key", api_key_id=principal.key_id)
    return store.Recorder(user.user_id, user.email)


RecorderDep = Annotated[store.Recorder, Depends(_recorder)]


def _refused(exc: Exception) -> HTTPException:
    code = status.HTTP_404_NOT_FOUND if isinstance(exc, store.NotFound) else status.HTTP_409_CONFLICT
    return HTTPException(status_code=code, detail=str(exc))


async def _actor(session: SessionDep, workspace_id: uuid.UUID, spec: ActorSpec | None) -> store.Actor | None:
    if spec is None:
        return None
    if spec.user_id is not None:
        return await store.member_actor(session, workspace_id, spec.user_id)
    return store.Actor.named(spec.name or "")


def _elements(specs: Sequence[ElementSpec]) -> list[store.ElementRef]:
    return [store.ElementRef(s.model_id, s.entity_name, s.column_name, s.column_stable_id, s.relationship_ref)
            for s in specs]


async def _view(session: SessionDep, decision: Decision) -> DecisionView:
    events = await store.events_of(session, decision.decision_id)
    return DecisionView.model_validate({
        **_fields(decision, events),
        "elements": [_element(e) for e in await store.elements_of(session, decision.decision_id)]})


def _fields(decision: Decision, events: Sequence[DecisionEvent]) -> dict[str, object]:
    return {
        "decision_id": decision.decision_id, "workspace_id": decision.workspace_id, "question": decision.question,
        "status": decision.status, "blocking": decision.blocking, "origin": decision.origin,
        "hypothesis": decision.hypothesis, "confidence": decision.confidence,
        "assignee_user_id": decision.assignee_user_id, "domain_owner": decision.domain_owner,
        "decided_event_id": decision.decided_event_id,
        "attestation_status": store.attestation_status(events, decision.decided_event_id),
        "superseded_by": decision.superseded_by, "created_by_email": decision.created_by_email,
        "created_at": decision.created_at, "updated_at": decision.updated_at,
    }


def _element(row: DecisionElement) -> ElementView:
    return ElementView.model_validate(row, from_attributes=True)


async def _detail(session: SessionDep, decision: Decision) -> DecisionDetail:
    # The timestamps are server defaults: after a write they are only in the
    # database until read back.
    await session.refresh(decision, attribute_names=["created_at", "updated_at"])
    events = await store.events_of(session, decision.decision_id)
    withdrawn = store.withdrawn_evidence(events)
    evidence = (await session.execute(select(DecisionEvidence).where(
        DecisionEvidence.decision_id == decision.decision_id).order_by(DecisionEvidence.added_at))).scalars()
    return DecisionDetail.model_validate({
        **_fields(decision, events),
        "elements": [_element(e) for e in await store.elements_of(session, decision.decision_id)],
        "events": [EventView.model_validate(e, from_attributes=True) for e in events],
        "evidence": [EvidenceView(evidence_id=e.evidence_id, kind=e.kind, ref_id=e.ref_id, ref_text=e.ref_text,
                                  snapshot=e.snapshot, added_by_email=e.added_by_email, added_at=e.added_at,
                                  withdrawn=e.evidence_id in withdrawn) for e in evidence]})


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
@router.get("/workspaces/{workspace_id}/decisions", response_model=DecisionsResponse,
            summary="This workspace's decisions, newest first")
async def list_decisions(session: SessionDep, workspace: WorkspaceViewer) -> DecisionsResponse:
    rows = (await session.execute(select(Decision).where(Decision.workspace_id == workspace.workspace_id)
                                  .order_by(Decision.created_at.desc(), Decision.decision_id))).scalars().all()
    return DecisionsResponse(workspace_id=workspace.workspace_id, decisions=[await _view(session, d) for d in rows])


@router.get("/decisions/{decision_id}", response_model=DecisionDetail,
            summary="A decision with its full history and evidence")
async def get_decision(session: SessionDep, decision: DecisionViewer) -> DecisionDetail:
    return await _detail(session, decision)


# ---------------------------------------------------------------------------
# Adding to a record (an API key may)
# ---------------------------------------------------------------------------
@router.post("/workspaces/{workspace_id}/decisions", response_model=DecisionDetail,
             status_code=status.HTTP_201_CREATED, summary="Open a decision: a question to be answered")
async def open_decision(body: OpenRequest, session: SessionDep, workspace: WorkspaceMemberDep,
                        recorder: RecorderDep) -> DecisionDetail:
    try:
        decision = await store.open_decision(
            session, workspace.workspace_id, body.question, recorder,
            actor=await _actor(session, workspace.workspace_id, body.actor), channel=body.channel,
            blocking=body.blocking, elements=_elements(body.elements), assignee_user_id=body.assignee_user_id,
            domain_owner=body.domain_owner)
    except (store.NotFound, store.Refused) as exc:
        raise _refused(exc) from exc
    return await _detail(session, decision)


@router.post("/decisions/{decision_id}/proposals", response_model=DecisionDetail,
             summary="Propose an answer (a candidate; nothing is decided)")
async def propose(body: ProposeRequest, session: SessionDep, decision: DecisionMember,
                  recorder: RecorderDep) -> DecisionDetail:
    try:
        await store.propose(session, decision, recorder, body.hypothesis, confidence=body.confidence,
                            actor=await _actor(session, decision.workspace_id, body.actor), channel=body.channel)
    except (store.NotFound, store.Refused) as exc:
        raise _refused(exc) from exc
    return await _detail(session, decision)


@router.post("/decisions/{decision_id}/comments", response_model=DecisionDetail, summary="Comment on a decision")
async def comment(body: CommentRequest, session: SessionDep, decision: DecisionMember,
                  recorder: RecorderDep) -> DecisionDetail:
    try:
        await store.comment(session, decision, recorder, body.text,
                            actor=await _actor(session, decision.workspace_id, body.actor), channel=body.channel)
    except (store.NotFound, store.Refused) as exc:
        raise _refused(exc) from exc
    return await _detail(session, decision)


@router.post("/decisions/{decision_id}/evidence", response_model=DecisionDetail,
             summary="Cite evidence: a row by id, or a document or note by its text")
async def add_evidence(body: EvidenceRequest, session: SessionDep, decision: DecisionMember,
                       recorder: RecorderDep) -> DecisionDetail:
    try:
        await store.add_evidence(session, decision, recorder, body.kind, ref_id=body.ref_id,
                                 ref_text=body.ref_text, snapshot=body.snapshot)
    except (store.NotFound, store.Refused) as exc:
        raise _refused(exc) from exc
    return await _detail(session, decision)


# ---------------------------------------------------------------------------
# Settling what a record says (a person signed in)
# ---------------------------------------------------------------------------
@router.post("/decisions/{decision_id}/decide", response_model=DecisionDetail, dependencies=Person,
             summary="Record a decision accepting a proposal: attested if your own, else awaiting attestation")
async def decide(body: DecideRequest, session: SessionDep, decision: DecisionMember,
                 recorder: RecorderDep) -> DecisionDetail:
    try:
        await store.decide(session, decision, recorder, body.accepts,
                           actor=await _actor(session, decision.workspace_id, body.actor), channel=body.channel,
                           occurred_on=body.occurred_on)
    except (store.NotFound, store.Refused) as exc:
        raise _refused(exc) from exc
    return await _detail(session, decision)


@router.post("/decisions/{decision_id}/attest", response_model=DecisionDetail, dependencies=Person,
             summary="Confirm a decision recorded for you is what you decided")
async def attest(session: SessionDep, decision: DecisionViewer, recorder: RecorderDep) -> DecisionDetail:
    try:
        await store.attest(session, decision, recorder)
    except (store.NotFound, store.Refused) as exc:
        raise _refused(exc) from exc
    return await _detail(session, decision)


@router.post("/decisions/{decision_id}/reject", response_model=DecisionDetail, dependencies=Person,
             summary="Say a decision recorded for you is not what you decided (it returns to proposed)")
async def reject(session: SessionDep, decision: DecisionViewer, recorder: RecorderDep,
                 body: RejectRequest | None = None) -> DecisionDetail:
    try:
        await store.reject_attestation(session, decision, recorder, body.reason if body else None)
    except (store.NotFound, store.Refused) as exc:
        raise _refused(exc) from exc
    return await _detail(session, decision)


@router.post("/decisions/{decision_id}/supersede", response_model=DecisionDetail, dependencies=Person,
             status_code=status.HTTP_201_CREATED,
             summary="Replace a non-blocking decision with a new open one; returns the replacement")
async def supersede(body: SupersedeRequest, session: SessionDep, decision: DecisionMember,
                    recorder: RecorderDep) -> DecisionDetail:
    if decision.blocking:
        # Superseding a blocking decision settles it, so it needs an approver
        # and the second-person check; this route never does that.
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="this decision is blocking: superseding it is settled by an approver")
    try:
        replacement = await store.supersede(session, decision, recorder, body.question,
                                            elements=None if body.elements is None else _elements(body.elements))
    except (store.NotFound, store.Refused) as exc:
        raise _refused(exc) from exc
    return await _detail(session, replacement)


@router.post("/decisions/{decision_id}/evidence/{evidence_id}/withdraw", response_model=DecisionDetail,
             dependencies=Person, summary="Withdraw cited evidence (it stays in the record, marked withdrawn)")
async def withdraw_evidence(evidence_id: uuid.UUID, session: SessionDep, decision: DecisionMember,
                            recorder: RecorderDep) -> DecisionDetail:
    try:
        await store.withdraw_evidence(session, decision, recorder, evidence_id)
    except (store.NotFound, store.Refused) as exc:
        raise _refused(exc) from exc
    return await _detail(session, decision)


@router.put("/decisions/{decision_id}/assignee", response_model=DecisionDetail, dependencies=Person,
            summary="Assign the decision to a member, or to nobody")
async def change_assignee(body: AssigneeRequest, session: SessionDep, decision: DecisionMember,
                          recorder: RecorderDep) -> DecisionDetail:
    try:
        await store.change_assignee(session, decision, recorder, body.assignee_user_id)
    except (store.NotFound, store.Refused) as exc:
        raise _refused(exc) from exc
    return await _detail(session, decision)


@router.put("/decisions/{decision_id}/domain-owner", response_model=DecisionDetail, dependencies=Person,
            summary="Name the domain that owns the question, or nobody")
async def change_domain_owner(body: DomainOwnerRequest, session: SessionDep, decision: DecisionMember,
                              recorder: RecorderDep) -> DecisionDetail:
    try:
        await store.change_domain_owner(session, decision, recorder, body.domain_owner)
    except (store.NotFound, store.Refused) as exc:
        raise _refused(exc) from exc
    return await _detail(session, decision)


@router.post("/decisions/{decision_id}/changes", response_model=DecisionDetail, dependencies=Person,
             summary="Record the model version a decided change landed in")
async def link_change(body: ChangeLinkRequest, session: SessionDep, decision: DecisionMember,
                      recorder: RecorderDep) -> DecisionDetail:
    try:
        await store.link_change(session, decision, recorder, body.model_id, body.version)
    except (store.NotFound, store.Refused) as exc:
        raise _refused(exc) from exc
    return await _detail(session, decision)
