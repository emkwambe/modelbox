"""What a workspace holds and what still stands between it and a final export.

It works nothing out for itself. Whether a decision is open comes from
``decision_export.is_open``, a mapping's columns from ``mapping.report``, its
standing from ``mapping_store.standing`` and what changed from
``mapping_lapse.explain``, and a model's label from ``approval.export_state``,
which is what the export itself carries. So the page cannot say one thing and
the record another.

**Drift.** The deployed schema a person compares is read in memory and never
kept, so what is shown is the count from the latest comparison of each model,
as its audit event recorded it, with when it was made. A later comparison that
finds nothing takes the item away.
"""

from __future__ import annotations

import datetime
import uuid
from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.metadata_store import (
    AuditEvent,
    DataModel,
    Decision,
    DecisionEvidence,
    EgressAudit,
    MappingDocument,
    ModelEntity,
    Workspace,
)
from app.schemas.overview import (
    ApproveStep,
    AttentionItem,
    DecideStep,
    DriftCounts,
    EgressWeek,
    ExportStep,
    ImportStep,
    MapStep,
    ModelRow,
)
from app.services import (
    approval,
    decision_export,
    decision_store,
    mapping_lapse,
    separation,
)
from app.services import mapping_store as mappings
from app.services.export_label import ExportApproval, flatten

#: How far back the ledger is counted.
EGRESS_DAYS = 7

#: The evidence pack's invented schemas, by file name (``evidence/schemas``).
EXAMPLE_FILES = frozenset({"example_legacy_cu.sql", "example_core_cu.sql"})


async def models_of(session: AsyncSession, workspace: Workspace) -> list[DataModel]:
    return list((await session.execute(
        select(DataModel).where(DataModel.workspace_id == workspace.workspace_id)
        .order_by(DataModel.created_at.desc(), DataModel.model_id))).scalars())


def holds_example_data(models: list[DataModel]) -> bool:
    return any((m.import_report or {}).get("file") in EXAMPLE_FILES for m in models)


async def egress_week(session: AsyncSession, workspace: Workspace, now: datetime.datetime) -> EgressWeek:
    """Attempts, not outcomes: a request that failed still left."""
    async def count(whose: object) -> int:
        found = await session.execute(select(func.count()).select_from(EgressAudit).where(
            EgressAudit.event == "ATTEMPT", EgressAudit.occurred_at >= now - datetime.timedelta(days=EGRESS_DAYS),
            whose))  # type: ignore[arg-type]
        return int(found.scalar_one())

    return EgressWeek(days=EGRESS_DAYS, requests=await count(EgressAudit.workspace_id == workspace.workspace_id),
                      unattributed=await count(EgressAudit.workspace_id.is_(None)))


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
def _export_reason(standing: ExportApproval) -> str:
    if not standing.final:
        return standing.label.removeprefix("draft: ")
    exceptions = len(standing.single_operator)
    note = f"; single-operator exceptions: {exceptions}" if exceptions else ""
    return f"approved at version {standing.version}, no blocking decision open{note}"


async def model_rows(session: AsyncSession, models: list[DataModel]) -> list[ModelRow]:
    tables: dict[uuid.UUID, int] = {model_id: n for model_id, n in (await session.execute(
        select(ModelEntity.model_id, func.count()).where(ModelEntity.model_id.in_([m.model_id for m in models]))
        .group_by(ModelEntity.model_id))).all()}
    rows = []
    for model in models:
        standing = await approval.export_state(session, model)
        rows.append(ModelRow(
            model_id=model.model_id, title=model.title, dialect=model.target_dialect, version=model.version_number,
            import_status=model.reconciliation_status, tables=tables.get(model.model_id, 0),
            export_final=standing.final, export_reason=_export_reason(standing)))
    return rows


def import_step(rows: list[ModelRow]) -> ImportStep:
    seen = Counter(r.import_status for r in rows)
    return ImportStep(imported=seen["reconciled"] + seen["unreconciled"], reconciled=seen["reconciled"],
                      not_imported=seen[None])


def export_step(rows: list[ModelRow]) -> ExportStep:
    final = sum(r.export_final for r in rows)
    return ExportStep(final=final, draft=len(rows) - final)


# ---------------------------------------------------------------------------
# Decisions
# ---------------------------------------------------------------------------
_SIGN_OFF = "sign-off by someone who did not shape it"
_AWAITS = {
    "open": ("no answer yet", f"No answer is proposed yet. Once decided, it needs {_SIGN_OFF}."),
    "proposed": ("answer proposed", f"Its proposed answer is not decided yet. It then needs {_SIGN_OFF}."),
    "decided": ("awaiting sign-off", f"It awaits {_SIGN_OFF}."),
}


async def decision_step(session: AsyncSession, workspace: Workspace) -> tuple[DecideStep, list[AttentionItem]]:
    decisions = (await session.execute(
        select(Decision).where(Decision.workspace_id == workspace.workspace_id, Decision.status != "superseded")
        .order_by(Decision.created_at, Decision.decision_id))).scalars().all()
    open_count, waiting = 0, []
    for decision in decisions:
        events = await decision_store.events_of(session, decision.decision_id)
        if not decision_export.is_open(decision, separation.settlement_of(decision, events)):
            continue
        open_count += 1
        if not decision.blocking:
            continue
        withdrawn = decision_store.withdrawn_evidence(events)
        cited = (await session.execute(select(DecisionEvidence.evidence_id).where(
            DecisionEvidence.decision_id == decision.decision_id))).scalars()
        state, reason = _AWAITS[decision.status]
        waiting.append(AttentionItem(
            kind="blocking_decision", title=flatten(decision.question), state=state, reason=reason,
            proposed_answer=flatten(decision.hypothesis) if decision.hypothesis else None,
            evidence_count=sum(1 for evidence_id in cited if evidence_id not in withdrawn),
            subject_id=decision.decision_id, since=decision.created_at))
    return DecideStep(open=open_count, settled=len(decisions) - open_count), waiting


# ---------------------------------------------------------------------------
# Mappings
# ---------------------------------------------------------------------------
def _lapse_reason(lapse: mapping_lapse.Lapse) -> str:
    """The first thing that changed, how many more, and what the approval covered."""
    named = [f"{c.element} {c.what}" for c in lapse.changes] + list(lapse.unexplained)
    more = f", and {len(named) - 1} more" if len(named) > 1 else ""
    covered = ("the mapping as it was" if all(c.side == "document" for c in lapse.changes) and not lapse.unexplained
               else "the old schema")
    return f"{flatten(named[0])}{more}. The approval covered {covered}, so it no longer holds."


async def mapping_step(session: AsyncSession,
                       workspace: Workspace) -> tuple[MapStep, ApproveStep, list[AttentionItem]]:
    documents = (await session.execute(
        select(MappingDocument).where(MappingDocument.workspace_id == workspace.workspace_id)
        .order_by(MappingDocument.created_at, MappingDocument.document_id))).scalars().all()
    columns: Counter[str] = Counter()
    standings: Counter[str] = Counter()
    lapsed = []
    for document in documents:
        loaded = await mappings.load(session, document)
        report = loaded.report()
        columns.update(total=report.total, mapped=report.mapped, explicitly_unmapped=report.unmapped,
                       pending=report.pending, silent=report.silent, in_drift=report.in_drift)
        standing = await mappings.standing(session, document)
        lapse = await mapping_lapse.explain(session, loaded, standing)
        standings["approved" if standing.approved else "draft" if lapse is None else "lapsed"] += 1
        if lapse is not None:
            lapsed.append(AttentionItem(
                kind="mapping_lapsed", title=document.title, state="approval lapsed", reason=_lapse_reason(lapse),
                subject_id=document.document_id, since=lapse.returned_at))
    return (MapStep(documents=len(documents), total=columns["total"], mapped=columns["mapped"],
                    explicitly_unmapped=columns["explicitly_unmapped"], pending=columns["pending"],
                    silent=columns["silent"], in_drift=columns["in_drift"]),
            ApproveStep(approved=standings["approved"], lapsed=standings["lapsed"], draft=standings["draft"]),
            lapsed)


# ---------------------------------------------------------------------------
# Drift
# ---------------------------------------------------------------------------
async def drift_items(session: AsyncSession, models: list[DataModel]) -> list[AttentionItem]:
    """The latest comparison of each model with a deployed schema, where it found any drift."""
    by_id = {str(m.model_id): m for m in models}
    events = (await session.execute(
        select(AuditEvent).where(
            AuditEvent.action == "ARTIFACT_GENERATED", AuditEvent.outcome == "SUCCESS",
            AuditEvent.resource_type == "model", AuditEvent.resource_id.in_(list(by_id)),
            AuditEvent.detail["artifact"].as_string() == "drift_report")
        .order_by(AuditEvent.occurred_at.desc()))).scalars()
    items, seen = [], set()
    for event in events:
        detail = event.detail or {}
        # A comparison made before its counts were recorded says nothing of what it found.
        if event.resource_id in seen or "drift" not in detail:
            continue
        seen.add(event.resource_id)
        found = DriftCounts(**detail["drift"])
        total = found.breaking + found.non_breaking + found.informational
        if not total:
            continue
        model = by_id[str(event.resource_id)]
        compared = detail["version"]
        since_then = "" if compared == model.version_number else f"; it is now at version {model.version_number}"
        items.append(AttentionItem(
            kind="drift", title=model.title, state="drift found",
            reason=(f"{total} {'difference' if total == 1 else 'differences'} from a deployed schema, classified by the "
                    f"published rules, when version {compared} was compared{since_then}."),
            drift=found, subject_id=model.model_id, since=event.occurred_at))
    return items
