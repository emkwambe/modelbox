"""A workspace on one page: what it holds, and what still stands in the way.

Every count, label, state and reason the home page shows is a field here. The
page writes none of its own.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Literal

from pydantic import BaseModel


class AiAssistance(BaseModel):
    #: A configured provider may be asked. It says nothing of whether one answers.
    on: bool
    #: Why it is off, in a sentence.
    reason: str | None
    #: Only a model runtime inside the appliance's own network may be asked.
    local_only: bool
    #: The regions a request may be sent to, by the router's rules for its tasks.
    regions: list[str]


class EgressWeek(BaseModel):
    """The egress ledger's last days, counted by attempt: one for each request."""

    days: int
    requests: int
    #: Attempts that name no workspace, on the whole appliance, so that no
    #: workspace's own count is read as everything that left.
    unattributed: int


class ImportStep(BaseModel):
    #: Models imported from a schema export, and those whose counts matched the file's.
    imported: int
    reconciled: int
    #: Models that did not come from a file, so have no counts to match.
    not_imported: int


class DecideStep(BaseModel):
    open: int
    settled: int


class MapStep(BaseModel):
    """Target columns, over every mapping document of the workspace."""

    documents: int
    total: int
    mapped: int
    explicitly_unmapped: int
    pending: int
    silent: int
    #: Mapped once, and what they were mapped to has changed since.
    in_drift: int


class ApproveStep(BaseModel):
    approved: int
    lapsed: int
    #: Never approved.
    draft: int


class ExportStep(BaseModel):
    final: int
    draft: int


class DriftCounts(BaseModel):
    breaking: int
    non_breaking: int
    informational: int


class AttentionItem(BaseModel):
    """One thing a person has to look at, and where."""

    kind: Literal["mapping_lapsed", "blocking_decision", "drift"]
    #: What it is about: a mapping's title, a decision's question, a model's title.
    title: str
    state: str
    reason: str
    #: What a decision proposes, and how much is cited for it.
    proposed_answer: str | None = None
    evidence_count: int | None = None
    drift: DriftCounts | None = None
    #: The mapping, the decision or the model, by ``kind``.
    subject_id: uuid.UUID
    #: Since when, if the records say.
    since: datetime.datetime | None = None


class ModelRow(BaseModel):
    model_id: uuid.UUID
    title: str
    dialect: str
    version: int
    #: ``reconciled``, ``unreconciled``, or null for a model not imported from a file.
    import_status: str | None
    tables: int
    export_final: bool
    #: Why an export is a draft, or what makes it final.
    export_reason: str


class WorkspaceOverview(BaseModel):
    workspace_id: uuid.UUID
    title: str
    #: It holds a model imported from one of the evidence pack's invented schemas.
    example_data: bool
    ai: AiAssistance
    egress: EgressWeek
    attention: list[AttentionItem]
    imports: ImportStep
    decisions: DecideStep
    mappings: MapStep
    approvals: ApproveStep
    exports: ExportStep
    models: list[ModelRow]
