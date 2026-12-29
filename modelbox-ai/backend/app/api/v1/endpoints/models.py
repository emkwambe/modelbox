"""Model synthesis & retrieval endpoints (workspace-scoped, Slice 3A)."""

from __future__ import annotations

import io
import uuid
import zipfile
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select

from app.api.v1.dependencies import (
    AuthenticatedDep,
    CurrentUserDep,
    ExporterServiceDep,
    ExportRecorderDep,
    ModelMemberDep,
    ModelViewerDep,
    SessionDep,
    SynthesisEngineDep,
    require_body_models_role,
    require_body_workspace_role,
    require_listed_workspaces,
    require_model_role,
)
from app.models.metadata_store import (
    VERIFIABLE_PROVENANCE,
    DataModel,
    FieldAttestation,
    User,
)
from app.schemas.data_model import (
    ContractExportResponse,
    ContractFormat,
    DictionaryExportResponse,
    DictionaryFormat,
    DiffRequest,
    DiffResponse,
    ExportApprovalView,
    ExportFormat,
    ExportGapSchema,
    ExportResponse,
    GraphUpdateRequest,
    ModelInfo,
    ModelUpdateRequest,
    SemanticEngine,
    SemanticExportResponse,
    SynthesizedModel,
    SynthesizeRequest,
    SynthesizeResponse,
    SyntheticSeedRequest,
    SyntheticSeedResponse,
    ValidationReport,
)
from app.schemas.dictionary import (
    AttestationsResponse,
    AttestationSummary,
    Conditions,
    FieldStatusSchema,
    VerifyRequest,
    VerifyResponse,
    VerifyResultSchema,
)
from app.services import (
    ai_failures,
    approval,
    attestation,
    audit_log,
    export_label,
    mapping_lapse,
)
from app.services.diff_engine import DiffEngine
from app.services.exporter_service import (
    ExporterError,
    ExporterService,
    export_dialect,
)
from app.services.graph_engine import GraphEngine
from app.services.graph_repository import GraphRepository
from app.services.sql_fragments import model_dialect

router = APIRouter(prefix="/model", tags=["models"])


async def _audit(action: str, user: User, model: DataModel, **detail: object) -> None:
    """Record a model-level event in the model's workspace."""
    await audit_log.record(
        action=action,
        actor_user_id=user.user_id,
        actor_email=user.email,
        workspace_id=model.workspace_id,
        resource_type="model",
        resource_id=str(model.model_id),
        detail={"title": model.title, **detail},
    )


async def _record(record_export: ExportRecorderDep, model: DataModel, **detail: object) -> None:
    """Record a model's export, or refuse it, before its file is returned."""
    await record_export("ARTIFACT_GENERATED", model.workspace_id, "model", model.model_id,
                        title=model.title, **detail)


async def _record_comparison(record_export: ExportRecorderDep, models: list[DataModel], payload: DiffRequest) -> None:
    """One event in each workspace the comparison reads from. An event names the
    other model only where that model is in the same workspace."""
    by_id = {m.model_id: m for m in models}
    source, target = by_id[payload.source_model_id], by_id[payload.target_model_id]
    if source.workspace_id == target.workspace_id:
        await _record(record_export, source, artifact="model_comparison", dialect=payload.dialect,
                      compared_with=str(target.model_id))
        return
    for model in (source, target):
        await _record(record_export, model, artifact="model_comparison", dialect=payload.dialect,
                      compared_with="a model in another workspace")


def _to_synthesized(saved: SynthesizeResponse, model: DataModel) -> SynthesizedModel:
    """Rebuild the LLM-shaped model from a persisted response DTO.

    409 for a model with no tables, which a person can leave by deleting every
    one on the canvas: there is nothing to compare or export.
    """
    if not saved.entities:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=(
            f"“{model.title}” has no tables, so it cannot be compared or exported. Add a table to it and save it, "
            "or choose another model."))
    return SynthesizedModel(
        paradigm=saved.paradigm,
        entities=saved.entities,
        relationships=saved.relationships,
        suggested_metrics=saved.suggested_metrics,
        sequences=saved.sequences,
    )


@router.post(
    "/synthesize",
    response_model=SynthesizeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Synthesize a data model from natural language or documents",
)
async def synthesize_model(
    payload: SynthesizeRequest,
    engine: SynthesisEngineDep,
    user: CurrentUserDep,
    workspace_id: Annotated[uuid.UUID, Depends(require_body_workspace_role("MEMBER"))],
) -> SynthesizeResponse:
    """Generate, validate, and persist a data model (FR-1, Blueprint §6).

    MEMBER+ in the target workspace; when omitted, a personal workspace is
    resolved/created for the user. 422 if the text holds rows of data, which
    are not sent; 502 or 503 if no provider could do it, saying why.
    """
    payload.workspace_id = workspace_id
    with ai_failures.answered_plainly(ai_failures.SYNTHESIS):
        return await engine.synthesize(payload, user_id=user.user_id)


@router.get(
    "",
    response_model=list[ModelInfo],
    summary="List models in the caller's workspaces",
)
async def list_models(
    session: SessionDep,
    ws_ids: Annotated[list[uuid.UUID], Depends(require_listed_workspaces("VIEWER"))],
) -> list[ModelInfo]:
    """List models the caller can access, newest first (FR-2.2 diff selector).

    An optional ``workspace_id`` query parameter narrows to one workspace.
    """
    if not ws_ids:
        return []

    rows = (
        await session.execute(
            select(DataModel)
            .where(DataModel.workspace_id.in_(ws_ids))
            .order_by(DataModel.created_at.desc())
        )
    ).scalars().all()
    return [ModelInfo.model_validate(row) for row in rows]


@router.post(
    "/diff",
    response_model=DiffResponse,
    summary="Diff two models into migration DDL + breaking changes",
)
async def diff_models(
    payload: DiffRequest,
    engine: SynthesisEngineDep,
    record_export: ExportRecorderDep,
    models: Annotated[
        list[DataModel],
        Depends(require_body_models_role("VIEWER", ("source_model_id", "target_model_id"))),
    ],
) -> DiffResponse:
    """Compare a source (V1) and target (V2) model into ALTER DDL (FR-2.2).

    Both models are authorized independently, VIEWER+ in each one's workspace.
    Emits dialect-specific migration statements and flags destructive/breaking
    changes. Recorded before it is returned, as an export is, in the workspace
    of each model it reads. 409 if either has no tables.
    """
    source_model = await engine.get_model(payload.source_model_id)
    target_model = await engine.get_model(payload.target_model_id)
    assert source_model is not None and target_model is not None

    # Column ids are shared only between versions of one model; two saved
    # models number their columns independently (owner decision, Step 6).
    by_id = {m.model_id: m for m in models}
    result = DiffEngine(payload.dialect).diff_report(
        _to_synthesized(source_model, by_id[payload.source_model_id]),
        _to_synthesized(target_model, by_id[payload.target_model_id]),
        same_model=payload.source_model_id == payload.target_model_id,
    )
    await _record_comparison(record_export, models, payload)
    return DiffResponse(
        source_model_id=payload.source_model_id,
        target_model_id=payload.target_model_id,
        dialect=payload.dialect,
        alter_statements=result.statements,
        breaking_changes=result.breaking,
        semantic_breaks=result.semantic,
        data_loss=result.data_loss,
    )


@router.post(
    "/validate-graph",
    response_model=ValidationReport,
    summary="Validate an unsaved graph (Trainer labs / pre-save checks)",
)
async def validate_graph(
    payload: GraphUpdateRequest, user: AuthenticatedDep
) -> ValidationReport:
    """Run the linter on a submitted graph without persisting it."""
    return GraphEngine().validate(payload.entities, payload.relationships)


@router.get(
    "/{model_id}",
    response_model=SynthesizeResponse,
    summary="Retrieve a persisted data model",
)
async def get_model(
    engine: SynthesisEngineDep, model: ModelViewerDep
) -> SynthesizeResponse:
    """Return a previously synthesized model by id (workspace-scoped)."""
    result = await engine.get_model(model.model_id)
    if result is None:  # pragma: no cover - AuthorizedModelDep already checked
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Model not found."
        )
    return result


@router.patch(
    "/{model_id}",
    response_model=ModelInfo,
    summary="Update model metadata (title / dialect)",
)
async def update_model(
    payload: ModelUpdateRequest,
    session: SessionDep,
    model: ModelMemberDep,
    user: CurrentUserDep,
) -> ModelInfo:
    """Patch model metadata. Requires MEMBER or higher (FR-6, Slice B2).

    A change of title or target dialect changes what the model states (the
    title names the ODCS contract and heads the dictionary), so it makes a new
    version, as a graph edit does, and an approval of the old version no longer
    covers it. Setting either to the value it already has changes nothing.
    """
    changed = [f for f in ("title", "target_dialect") if getattr(payload, f) is not None]
    restated = False
    if payload.title is not None and payload.title != model.title:
        model.title = payload.title
        restated = True
    if payload.target_dialect is not None and payload.target_dialect != model.target_dialect:
        model.target_dialect = payload.target_dialect
        restated = True
    if restated:
        _new_version(model)
    await session.flush()
    await _audit("MODEL_UPDATED", user, model, fields=changed, version=model.version_number)
    return ModelInfo.model_validate(model)


def _new_version(model: DataModel) -> None:
    """The model now states something its approved version did not."""
    model.version_number += 1


@router.delete(
    "/{model_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a model (ADMIN or OWNER only)",
)
async def delete_model(
    session: SessionDep,
    user: CurrentUserDep,
    model: Annotated[DataModel, Depends(require_model_role("ADMIN"))],
) -> Response:
    """Delete a model and its graph (cascade). Requires ADMIN or higher."""
    await _audit("MODEL_DELETED", user, model, version=model.version_number)
    await session.delete(model)
    await session.flush()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{model_id}/approve",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Record sign-off on a model (APPROVER or higher)",
)
async def approve_model(
    user: CurrentUserDep,
    model: Annotated[DataModel, Depends(require_model_role("APPROVER"))],
) -> Response:
    """Record that a named person signed off on this model, and when.

    **This exists so that the APPROVER role is not decorative.** A remediation
    programme's central question is *who signed off on this model*, and a role
    that grants nothing cannot be asked it. The approval is written to the audit
    trail rather than to a column on the model, for the reason the trail exists:
    a column holds the latest answer and silently loses every previous one,
    while the question a reviewer asks is usually about a version that is no
    longer current.

    Deliberately not a workflow. There is no pending state, no request-changes,
    and model sign-off itself has no second-person rule. Modelling decisions
    are recorded separately, in the decision ledger (``/decisions``), with
    their own proposals, decisions and attestations; this route records a
    model's sign-off and nothing more. What is claimed is exactly what is
    recorded: this person, this model, this moment.
    """
    await audit_log.record(
        action="MODEL_APPROVED",
        actor_user_id=user.user_id,
        actor_email=user.email,
        workspace_id=model.workspace_id,
        resource_type="model",
        resource_id=str(model.model_id),
        detail={"title": model.title, "version": model.version_number},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put(
    "/{model_id}/graph",
    response_model=ValidationReport,
    summary="Persist canvas edits (replace the model graph)",
)
async def replace_model_graph(
    payload: GraphUpdateRequest,
    session: SessionDep,
    model: ModelMemberDep,
    user: CurrentUserDep,
) -> ValidationReport:
    """Replace a model's graph with the canvas's current state (FR-1.2).

    Requires MEMBER+. Re-validates and bumps the model version. Each value
    this save changes records the caller as its provenance, and a verified
    field whose value changes lapses to pending (Step 4b).
    """
    known = await attestation.levels(session, model.workspace_id)
    foreign = sorted({str(c.classification_level_id) for e in payload.entities for c in e.columns
                      if c.classification_level_id is not None and c.classification_level_id not in known})
    if foreign:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"classification_level_id {foreign} is not a level of this workspace's classification scale",
        )
    await GraphRepository(session).replace_graph(
        model.model_id, payload.entities, payload.relationships,
        source="person", actor=attestation.Actor(user.user_id, user.email),
    )
    model.version_number += 1
    await session.flush()
    await _audit("MODEL_UPDATED", user, model, fields=["graph"], version=model.version_number,
                 schema=await mapping_lapse.saved_schema(session, model.model_id))
    return GraphEngine().validate(payload.entities, payload.relationships, dialect=model_dialect(model))


def _field_status(key: tuple[str, str | None, str], row: FieldAttestation | None) -> dict[str, object]:
    entity, column, field = key
    return {
        "entity": entity, "column": column, "field": field,
        "status": row.status if row is not None else "recorded",
        "provenance": row.provenance if row is not None else None,
        "provenance_by": row.provenance_by if row is not None else None,
        "provenance_at": row.provenance_at if row is not None else None,
        "verified_by": row.verified_by if row is not None else None,
        "verified_at": row.verified_at if row is not None else None,
    }


@router.get(
    "/{model_id}/attestations",
    response_model=AttestationsResponse,
    summary="Each dictionary field's status and provenance",
)
async def list_attestations(session: SessionDep, model: ModelViewerDep) -> AttestationsResponse:
    """Every field that holds a value, with its status: verified, pending
    (provenance recorded, awaiting review) or recorded (no provenance)."""
    listed, counts = await attestation.field_list(session, model)
    return AttestationsResponse(
        model_id=model.model_id,
        summary=AttestationSummary(**counts),
        fields=[FieldStatusSchema(**_field_status(key, row)) for key, row in listed],  # type: ignore[arg-type]
    )


@router.post(
    "/{model_id}/attestations/verify",
    response_model=VerifyResponse,
    summary="Verify fields whose three conditions hold (APPROVER or higher)",
)
async def verify_fields(
    payload: VerifyRequest,
    session: SessionDep,
    user: CurrentUserDep,
    model: Annotated[DataModel, Depends(require_model_role("APPROVER"))],
) -> VerifyResponse:
    """Ask for fields to be verified; the application decides.

    A field becomes verified only when all three hold: the model is a
    reconciled import, the field's definition passes the machine-checkable
    ISO/IEC 11179-4 rules, and the field's provenance is recorded and is not
    an AI draft. The request cannot state a status. Every field is answered
    with the conditions as found, so a reviewer sees what is missing.
    """
    requested = None if payload.fields is None else [(f.entity, f.column, f.field) for f in payload.fields]
    try:
        results = await attestation.verify(session, model, requested, attestation.Actor(user.user_id, user.email))
    except attestation.UnknownField as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    _, counts = await attestation.field_list(session, model)
    return VerifyResponse(
        model_id=model.model_id,
        summary=AttestationSummary(**counts),
        results=[VerifyResultSchema(
            **_field_status(evaluation.key, row),  # type: ignore[arg-type]
            conditions=Conditions(
                reconciled_import=evaluation.reconciled_import,
                definition_failures=evaluation.definition_failures,
                provenance=evaluation.provenance,
                provenance_verifiable=evaluation.provenance in VERIFIABLE_PROVENANCE,
            ),
        ) for evaluation, row in results],
    )


@router.post(
    "/{model_id}/validate",
    response_model=ValidationReport,
    summary="Re-run topological/structural validation on a model",
)
async def validate_model(
    engine: SynthesisEngineDep, model: ModelViewerDep
) -> ValidationReport:
    """Re-check a persisted model's graph for lint issues (FR-2.3)."""
    report = await engine.validate_model(model.model_id)
    if report is None:  # pragma: no cover - AuthorizedModelDep already checked
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Model not found."
        )
    return report


@router.get(
    "/{model_id}/export",
    response_model=ExportResponse,
    summary="Export a model as SQL DDL, dbt, or Cube.js artifacts",
)
async def export_model(
    engine: SynthesisEngineDep,
    session: SessionDep,
    model: ModelViewerDep,
    record_export: ExportRecorderDep,
    export_format: ExportFormat = Query(ExportFormat.DDL, alias="format"),
    dialect: str | None = Query(None, description="The target dialect. Unset, the model's own."),
    target_has_ltree: bool = Query(False, description=(
        "The target PostgreSQL has, or may create, the ltree extension: HIERARCHYID is written as LTREE "
        "and the file starts with CREATE EXTENSION IF NOT EXISTS ltree. Off: it is a named gap.")),
    target_has_postgis: bool = Query(False, description=(
        "The target PostgreSQL has, or may create, PostGIS: GEOGRAPHY is written as PostGIS geography and "
        "the file starts with CREATE EXTENSION IF NOT EXISTS postgis. Off: it is a named gap.")),
) -> ExportResponse:
    """Generate downloadable artifacts from a persisted model (FR-4)."""
    result = await engine.get_model(model.model_id)
    assert result is not None  # guaranteed by AuthorizedModelDep
    exporter = _exporter_for(model)
    dialect = dialect or export_dialect(model.target_dialect) or "snowflake"
    extensions = frozenset(name for name, stated in (("ltree", target_has_ltree), ("postgis", target_has_postgis))
                           if stated)
    if extensions and export_format != ExportFormat.DDL:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="target_has_ltree and target_has_postgis apply to a DDL export only")
    gaps: list[ExportGapSchema] = []
    try:
        if export_format == ExportFormat.DDL:
            ddl = exporter.generate_ddl_export(_to_synthesized(result, model), dialect, extensions)
            files = {f"model_{dialect}.sql": ddl.sql}
            gaps = [ExportGapSchema(kind=gap.kind, entity=gap.entity, detail=gap.detail) for gap in ddl.gaps]
        else:
            files = exporter.export(_to_synthesized(result, model), export_format.value, dialect)
    except ExporterError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    rendered = _rendered_dialect(export_format, dialect)
    state = (await approval.export_state(session, model)).rendered_for(rendered)
    files = export_label.apply(files, export_format.value, state)
    await _record(record_export, model, artifact=export_format.value, dialect=dialect)

    return ExportResponse(
        model_id=model.model_id,
        format=export_format,
        dialect=rendered,
        files=files,
        gaps=gaps,
        approval=_approval_view(state),
    )


def _rendered_dialect(export_format: ExportFormat, dialect: str) -> str | None:
    """The dialect an export was rendered in: DDL, and dbt, whose staging
    models cast to the dialect's types. A Cube schema has none."""
    return dialect if export_format in (ExportFormat.DDL, ExportFormat.DBT) else None


def _approval_view(state: export_label.ExportApproval) -> ExportApprovalView:
    return ExportApprovalView.model_validate(state.as_dict())


def _exporter_for(model: DataModel) -> ExporterService:
    """An exporter that reads the model in its own dialect, as the linter does."""
    return ExporterService(source_dialect=model_dialect(model))


@router.post(
    "/{model_id}/export/synthetic-data",
    response_model=SyntheticSeedResponse,
    summary="Generate referentially-intact synthetic seed data (FR-2.4)",
)
async def export_synthetic_data(
    payload: SyntheticSeedRequest,
    engine: SynthesisEngineDep,
    session: SessionDep,
    model: ModelViewerDep,
    record_export: ExportRecorderDep,
) -> SyntheticSeedResponse:
    """Emit FK-safe mock rows as SQL INSERTs or a CSV bundle (FR-2.4)."""
    result = await engine.get_model(model.model_id)
    assert result is not None  # guaranteed by AuthorizedModelDep

    dialect = payload.dialect or export_dialect(model.target_dialect) or "postgres"
    seed = _exporter_for(model).generate_synthetic_seed(
        _to_synthesized(result, model),
        row_count=payload.row_count_per_entity,
        seed_format=payload.format,
        dialect=dialect,
    )
    state = (await approval.export_state(session, model)).rendered_for(dialect)
    await _record(record_export, model, artifact="synthetic-data", format=payload.format)
    return SyntheticSeedResponse(
        model_id=model.model_id,
        format=payload.format,
        dialect=dialect,
        row_count_per_entity=payload.row_count_per_entity,
        generation_order=seed.generation_order,
        # SQL takes the label as comments; CSV seeds are data and carry nothing.
        files=export_label.apply(seed.files, "seed", state),
        rows_skipped=seed.rows_skipped,
        approval=_approval_view(state),
    )


@router.get(
    "/{model_id}/export/contract",
    response_model=ContractExportResponse,
    summary="Export a governance data contract (ODCS / Avro / Protobuf)",
)
async def export_contract(
    engine: SynthesisEngineDep,
    exporter: ExporterServiceDep,
    session: SessionDep,
    model: ModelViewerDep,
    record_export: ExportRecorderDep,
    contract_format: ContractFormat = Query(ContractFormat.OPENDATACONTRACT, alias="format"),
) -> ContractExportResponse:
    """Generate a data contract from a persisted model (FR-2.3, Phase 3)."""
    result = await engine.get_model(model.model_id)
    assert result is not None  # guaranteed by AuthorizedModelDep
    try:
        files = exporter.export_data_contract(
            _to_synthesized(result, model), contract_format.value, dataset_name=model.title
        )
    except ExporterError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    state = await approval.export_state(session, model)
    kind = "odcs" if contract_format == ContractFormat.OPENDATACONTRACT else contract_format.value
    await _record(record_export, model, artifact="contract", format=contract_format.value)
    return ContractExportResponse(
        model_id=model.model_id, format=contract_format, files=export_label.apply(files, kind, state),
        approval=_approval_view(state),
    )


@router.get(
    "/{model_id}/export/semantic",
    response_model=SemanticExportResponse,
    summary="Export a semantic layer (Cube.js / LookML / MetricFlow)",
)
async def export_semantic(
    engine: SynthesisEngineDep,
    exporter: ExporterServiceDep,
    session: SessionDep,
    model: ModelViewerDep,
    record_export: ExportRecorderDep,
    semantic_engine: SemanticEngine = Query(SemanticEngine.CUBE, alias="engine"),
) -> SemanticExportResponse:
    """Generate a BI semantic-layer definition from a model (FR-2.3, Phase 3)."""
    result = await engine.get_model(model.model_id)
    assert result is not None  # guaranteed by AuthorizedModelDep
    try:
        files = exporter.export_semantic_layer(
            _to_synthesized(result, model), semantic_engine.value
        )
    except ExporterError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    state = await approval.export_state(session, model)
    await _record(record_export, model, artifact="semantic", engine=semantic_engine.value)
    return SemanticExportResponse(
        model_id=model.model_id, engine=semantic_engine,
        files=export_label.apply(files, semantic_engine.value, state), approval=_approval_view(state),
    )


@router.get(
    "/{model_id}/export/dictionary",
    response_model=DictionaryExportResponse,
    summary="Export a data dictionary (Markdown/HTML/JSON/CSV)",
)
async def export_dictionary(
    engine: SynthesisEngineDep,
    exporter: ExporterServiceDep,
    session: SessionDep,
    model: ModelViewerDep,
    record_export: ExportRecorderDep,
    dictionary_format: DictionaryFormat = Query(
        DictionaryFormat.MARKDOWN, alias="format"
    ),
) -> DictionaryExportResponse:
    """Generate a documentation artifact from a persisted model (Pick 2)."""
    result = await engine.get_model(model.model_id)
    assert result is not None  # guaranteed by AuthorizedModelDep
    rows = await attestation.statuses(session, model.model_id)
    state = await approval.export_state(session, model)
    try:
        files = exporter.export_data_dictionary(
            _to_synthesized(result, model), dictionary_format.value, dataset_name=model.title,
            reconciliation=model.reconciliation_status,
            statuses=attestation.status_map(rows),
            levels=await attestation.levels(session, model.workspace_id),
            approval=state.as_dict(),
        )
    except ExporterError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    await _record(record_export, model, artifact="dictionary", format=dictionary_format.value)
    return DictionaryExportResponse(
        model_id=model.model_id, format=dictionary_format, files=files, approval=_approval_view(state)
    )


@router.get(
    "/{model_id}/export/zip",
    summary="Download a multi-file artifact bundle as a .zip",
    response_class=Response,
)
async def export_model_zip(
    engine: SynthesisEngineDep,
    session: SessionDep,
    model: ModelViewerDep,
    record_export: ExportRecorderDep,
    export_format: ExportFormat = Query(ExportFormat.DBT, alias="format"),
    dialect: str | None = Query(None, description="The target dialect. Unset, the model's own."),
) -> Response:
    """Pack a model's export artifacts into an in-memory zip archive (FR-4)."""
    result = await engine.get_model(model.model_id)
    assert result is not None  # guaranteed by AuthorizedModelDep
    exporter = _exporter_for(model)
    dialect = dialect or export_dialect(model.target_dialect) or "snowflake"
    try:
        files = exporter.export(_to_synthesized(result, model), export_format.value, dialect)
    except ExporterError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    state = (await approval.export_state(session, model)).rendered_for(_rendered_dialect(export_format, dialect))
    files = export_label.apply(files, export_format.value, state)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, content in files.items():
            archive.writestr(path, content)
    await _record(record_export, model, artifact=f"{export_format.value}.zip", dialect=dialect)

    filename = f"modelbox_{export_format.value}_{model.model_id}.zip"
    return Response(
        content=buffer.getvalue(),
        media_type="application/zip",
        # The label is ASCII by construction (questions are in the files, not here).
        headers={"Content-Disposition": f'attachment; filename="{filename}"',
                 "X-ModelBox-Approval": state.label},
    )
