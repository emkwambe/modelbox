"""A workspace: the caller's list of them, what they may do in one, and the
test of the AI provider that is run from it."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.api.v1.dependencies import (
    AuthenticatedDep,
    CurrentUserDep,
    GatewayDep,
    SessionDep,
    require_resource_role,
)
from app.api.v1.offers import OffersDep
from app.models.metadata_store import Workspace, WorkspaceMember
from app.schemas.data_model import ProviderTestResult, WorkspaceInfo
from app.schemas.offer import WorkspaceActions
from app.services import ai_failures
from app.services.llm_gateway import ProviderTrace

router = APIRouter(prefix="/workspaces", tags=["workspaces"])

WorkspaceViewer = Annotated[Workspace, Depends(require_resource_role("VIEWER", Workspace, "workspace_id", "path"))]
WorkspaceMemberDep = Annotated[Workspace, Depends(require_resource_role("MEMBER", Workspace, "workspace_id", "path"))]

#: The task whose provider is tested: the one a person asks for from the home page.
TESTED_TASK = "unstructured_doc_parsing"


@router.get(
    "",
    response_model=list[WorkspaceInfo],
    summary="List the caller's workspaces and their role in each",
)
async def list_workspaces(
    user: AuthenticatedDep, session: SessionDep
) -> list[WorkspaceInfo]:
    """Return every workspace the current user is a member of."""
    rows = (
        await session.execute(
            select(
                Workspace.workspace_id,
                Workspace.name,
                WorkspaceMember.role,
            )
            .join(
                WorkspaceMember,
                WorkspaceMember.workspace_id == Workspace.workspace_id,
            )
            .where(WorkspaceMember.user_id == user.user_id)
            .order_by(Workspace.name)
        )
    ).all()
    return [
        WorkspaceInfo(workspace_id=row[0], name=row[1], role=row[2])
        for row in rows
    ]


@router.get(
    "/{workspace_id}/actions",
    response_model=WorkspaceActions,
    summary="What you may start in this workspace, and why not",
)
async def workspace_actions(workspace: WorkspaceViewer, offers: OffersDep) -> WorkspaceActions:
    """For the home page and the decisions list. It records nothing and permits
    nothing: each act's own route applies the same checks when it is called."""
    async def nothing_more(_: bool) -> None:
        """Starting something new has no record whose state could refuse it."""

    ws = workspace.workspace_id
    return WorkspaceActions(
        open_decision=await offers.of("POST", "/workspaces/{workspace_id}/decisions", ws, nothing_more),
        import_schema=await offers.of("POST", "/import/ddl", ws, nothing_more),
        synthesize=await offers.of("POST", "/jobs/synthesize", ws, nothing_more),
        test_provider=await offers.of("POST", "/workspaces/{workspace_id}/provider-test", ws, nothing_more))


@router.post(
    "/{workspace_id}/provider-test",
    response_model=ProviderTestResult,
    summary="Send one minimal request to the AI provider synthesis asks first",
)
async def test_provider(workspace: WorkspaceMemberDep, user: CurrentUserDep, gateway: GatewayDep) -> ProviderTestResult:
    """Whether the configured provider answers, asked with one request.

    MEMBER+, as every route that calls a provider is. The request holds a fixed
    sentence and nothing from this appliance, and is in the egress ledger like
    any other. A provider that fails is an answer to the question, so it is
    reported with 200; ``sent`` is false if nothing left the appliance.
    """
    trace = ProviderTrace()
    problem = None
    try:
        await gateway.test_provider(
            TESTED_TASK, user_id=user.user_id, workspace_id=workspace.workspace_id, trace=trace)
    except ai_failures.GATEWAY_FAILURES as exc:
        problem = ai_failures.explain(exc, ai_failures.PROVIDER_TEST)
    provider = trace.contacted[0] if trace.contacted else None
    return ProviderTestResult(
        sent=provider is not None, answered=problem is None,
        provider=gateway.provider_label(provider) if provider else None,
        model=gateway.provider_model(provider) if provider else None, problem=problem)
