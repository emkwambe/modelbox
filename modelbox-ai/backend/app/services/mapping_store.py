"""Mapping documents in the store: every decision a person's, every one recorded.

Sprint 9 Step 3 (migration 0030). The rules live in ``app.services.mapping``;
this module reads and writes the rows. Every change to an entry or a proposal
is a decision: it writes a ``mapping_decisions`` row (append-only) with the
decider, the time and the evidence that was shown, and an ``audit_event``, in
the caller's transaction. The decider is always the authenticated caller,
passed in as an ``Actor``; nothing here takes it from a request body.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import uuid
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.metadata_store import (
    AuditEvent,
    ClassificationLevel,
    DataModel,
    MappingDecision,
    MappingDocument,
    MappingEntry,
    MappingEntrySource,
    MappingProposal,
)
from app.schemas.data_model import SynthesizedModel
from app.services import decision_store, separation
from app.services import mapping as rules
from app.services.attestation import read_model


@dataclass(frozen=True)
class Actor:
    """The person deciding: the authenticated caller, never a body field."""

    user_id: uuid.UUID
    email: str


class NotFound(LookupError):
    """A proposal or entry the document does not have."""


# ---------------------------------------------------------------------------
# Rows to rules, and back
# ---------------------------------------------------------------------------
def entry_of(row: MappingEntry) -> rules.Entry:
    return rules.Entry(
        mapping_key=row.mapping_key, kind=row.kind,
        target=rules.ColumnRef(row.target_entity, row.target_column, row.target_stable_id),
        sources=[rules.ColumnRef(s.source_entity, s.source_column, s.source_stable_id) for s in row.sources],
        fields={name: getattr(row, name) for name in rules.ENTRY_FIELDS if getattr(row, name) is not None},
        revision=row.revision, entry_id=str(row.entry_id), provenance_by=row.provenance_by,
        provenance_at=row.provenance_at.isoformat() if row.provenance_at else None)


def proposal_of(row: MappingProposal) -> rules.Proposal:
    return rules.Proposal(
        target=rules.ColumnRef(row.target_entity, row.target_column, row.target_stable_id),
        sources=[rules.ColumnRef(s["entity"], s["column"], s.get("stable_id")) for s in row.sources],
        name_similarity=row.name_similarity, type_compatibility=row.type_compatibility,
        confidence=row.confidence, method=row.method, method_version=row.method_version, status=row.status,
        proposal_id=str(row.proposal_id))


def _content(entry: rules.Entry | None) -> dict[str, object] | None:
    if entry is None:
        return None
    return {"kind": entry.kind, "target": asdict(entry.target), "sources": [asdict(s) for s in entry.sources],
            "fields": entry.fields}


# ---------------------------------------------------------------------------
# Reading a document
# ---------------------------------------------------------------------------
@dataclass
class Loaded:
    document: MappingDocument
    source: SynthesizedModel | None
    target: SynthesizedModel
    source_row: DataModel | None
    target_row: DataModel
    entries: list[rules.Entry]
    proposals: list[rules.Proposal]

    @property
    def source_deleted(self) -> bool:
        return self.document.source_model_id is None

    def report(self) -> rules.Report:
        return rules.report(self.entries, self.proposals, self.source, self.target, self.source_deleted)


#: A target model with no stored graph reads as empty.
_EMPTY = SynthesizedModel.model_construct(entities=[], relationships=[])


async def load(session: AsyncSession, document: MappingDocument) -> Loaded:
    await session.refresh(document, ["entries", "proposals"])
    for row in document.entries:
        await session.refresh(row, ["sources"])
    target_row = await session.get(DataModel, document.target_model_id)
    assert target_row is not None  # the document cascades with its target
    target = await read_model(session, document.target_model_id)
    source_row = await session.get(DataModel, document.source_model_id) if document.source_model_id else None
    source = await read_model(session, document.source_model_id) if document.source_model_id else None
    return Loaded(document, source, target or _EMPTY,
                  source_row, target_row, [entry_of(r) for r in document.entries],
                  [proposal_of(r) for r in document.proposals])


# ---------------------------------------------------------------------------
# Writing: documents
# ---------------------------------------------------------------------------
def _audit(session: AsyncSession, action: str, actor: Actor, document: MappingDocument,
           detail: dict[str, object]) -> None:
    session.add(AuditEvent(action=action, outcome="SUCCESS", scope="workspace", actor_user_id=actor.user_id,
                           actor_email=actor.email, workspace_id=document.workspace_id,
                           resource_type="mapping", resource_id=str(document.document_id), detail=detail))


async def create_document(session: AsyncSession, target: DataModel, source: DataModel, title: str,
                          actor: Actor, source_system: str | None = None,
                          target_system: str | None = None) -> MappingDocument:
    if source.workspace_id != target.workspace_id:
        raise rules.MappingError("the source and target models must be in the same workspace")
    document = MappingDocument(
        workspace_id=target.workspace_id, target_model_id=target.model_id, source_model_id=source.model_id,
        source_model_title=source.title, title=title, source_system=source_system, target_system=target_system,
        created_by_user_id=actor.user_id, created_by_email=actor.email)
    session.add(document)
    await session.flush()
    _audit(session, "MAPPING_DOCUMENT_CREATED", actor, document,
           {"title": title, "source_model_id": str(source.model_id), "target_model_id": str(target.model_id)})
    return document


async def delete_document(session: AsyncSession, document: MappingDocument, actor: Actor) -> None:
    """Every entry and proposal goes with it; its decisions stay in the ledger."""
    _audit(session, "MAPPING_DOCUMENT_DELETED", actor, document, {"title": document.title})
    await session.delete(document)
    await session.flush()


# ---------------------------------------------------------------------------
# Writing: decisions
# ---------------------------------------------------------------------------
def _evidence(loaded: Loaded, target: rules.ColumnRef, sources: list[rules.ColumnRef],
              proposal: rules.Proposal | None, before: rules.Entry | None,
              after: rules.Entry | None) -> dict[str, object]:
    """Exactly what was in front of the decider."""
    return {
        "target": rules.snapshot(loaded.target, target),
        "sources": [rules.snapshot(loaded.source, s) for s in sources],
        "proposal": None if proposal is None else {
            "proposal_id": proposal.proposal_id, "name_similarity": proposal.name_similarity,
            "type_compatibility": proposal.type_compatibility, "confidence": proposal.confidence,
            "method": proposal.method, "method_version": proposal.method_version},
        "model_versions": {"source": loaded.source_row.version_number if loaded.source_row else None,
                           "target": loaded.target_row.version_number},
        "before": _content(before),
        "after": _content(after),
    }


def _record(session: AsyncSession, loaded: Loaded, actor: Actor, decision: str, *,
            entry_id: uuid.UUID | None, mapping_key: str | None, proposal_id: uuid.UUID | None,
            evidence: dict[str, object], before: rules.Entry | None, after: rules.Entry | None) -> MappingDecision:
    document = loaded.document
    document.version += 1
    # The version this decision made places it before or after an approval.
    evidence = {**evidence, "document_version": document.version}
    # The id is set here, not at flush, so a proposal can name its decision.
    row = MappingDecision(
        decision_id=uuid.uuid4(), workspace_id=document.workspace_id, document_id=document.document_id, entry_id=entry_id,
        proposal_id=proposal_id, mapping_key=mapping_key, decision=decision, decided_by_user_id=actor.user_id,
        decided_by_email=actor.email, evidence=evidence,
        entry_digest_before=rules.digest(before) if before else None,
        entry_digest_after=rules.digest(after) if after else None)
    session.add(row)
    _audit(session, "MAPPING_DECIDED", actor, document,
           {"decision": decision, "mapping_key": mapping_key,
            "proposal_id": str(proposal_id) if proposal_id else None})
    return row


def _supersede(document: MappingDocument, target: rules.ColumnRef, keep: uuid.UUID | None) -> None:
    for p in document.proposals:
        if (p.target_entity, p.target_column) == (target.entity, target.column) and p.status == "pending" \
                and p.proposal_id != keep:
            p.status = "superseded"


def _write_entry(row: MappingEntry, entry: rules.Entry) -> None:
    row.kind = entry.kind
    for name in rules.ENTRY_FIELDS:
        setattr(row, name, entry.fields.get(name))
    row.sources = [MappingEntrySource(position=i, source_entity=s.entity, source_column=s.column,
                                      source_stable_id=s.stable_id) for i, s in enumerate(entry.sources)]
    row.value_digest = rules.digest(entry)


def _entry_row(document: MappingDocument, key: str) -> MappingEntry:
    row = next((r for r in document.entries if r.mapping_key == key), None)
    if row is None:
        raise NotFound(f"entry {key} is not in this mapping")
    return row


async def _new_entry(session: AsyncSession, loaded: Loaded, actor: Actor, kind: str, target: rules.ColumnRef,
                     sources: list[rules.ColumnRef], fields: dict[str, object], provenance: str,
                     proposal_id: uuid.UUID | None) -> tuple[MappingEntry, rules.Entry]:
    document = loaded.document
    if any((e.target.entity, e.target.column) == (target.entity, target.column) for e in loaded.entries):
        raise rules.MappingError(f"{target.entity}.{target.column} already has an entry; change it instead")
    key = f"M-{document.next_mapping_number:04d}"
    document.next_mapping_number += 1
    entry = rules.Entry(key, kind, target, sources, fields)
    row = MappingEntry(document_id=document.document_id, mapping_key=key, target_entity=target.entity,
                       target_column=target.column, target_stable_id=target.stable_id, provenance=provenance,
                       provenance_by=actor.email, provenance_at=datetime.datetime.now(datetime.UTC),
                       proposal_id=proposal_id)
    _write_entry(row, entry)
    document.entries.append(row)
    await session.flush()
    return row, entry


def _refs(model: SynthesizedModel | None, pairs: list[tuple[str, str]], what: str) -> list[rules.ColumnRef]:
    if model is None:
        raise rules.MappingError(f"the {what} model no longer exists")
    return [rules.ref_for(model, entity, column) for entity, column in pairs]


async def author(session: AsyncSession, loaded: Loaded, actor: Actor, target: tuple[str, str], kind: str,
                 sources: list[tuple[str, str]], fields: dict[str, object]) -> MappingEntry:
    """A person writes an entry: accepted by being written, the author both
    actor and recorder (owner, H3)."""
    target_ref = rules.ref_for(loaded.target, *target)
    source_refs = _refs(loaded.source, sources, "source") if sources else []
    clean = rules.validate_entry(kind, source_refs, fields)
    row, entry = await _new_entry(session, loaded, actor, kind, target_ref, source_refs, clean, "person", None)
    _supersede(loaded.document, target_ref, None)
    decision = "authored" if kind == "mapped" else "declared_unmapped"
    _record(session, loaded, actor, decision, entry_id=row.entry_id, mapping_key=row.mapping_key, proposal_id=None,
            evidence=_evidence(loaded, target_ref, source_refs, None, None, entry), before=None, after=entry)
    await session.flush()
    return row


def _proposal_row(document: MappingDocument, proposal_id: uuid.UUID) -> MappingProposal:
    row = next((p for p in document.proposals if p.proposal_id == proposal_id), None)
    if row is None:
        raise NotFound(f"proposal {proposal_id} is not in this mapping")
    if row.status != "pending":
        raise rules.MappingError(f"proposal {proposal_id} is {row.status}, not pending")
    return row


async def accept(session: AsyncSession, loaded: Loaded, actor: Actor, proposal_id: uuid.UUID,
                 sources: list[tuple[str, str]] | None = None,
                 fields: dict[str, object] | None = None) -> MappingEntry:
    """A person accepts a proposal as offered, or edits it first ('edited')."""
    prow = _proposal_row(loaded.document, proposal_id)
    proposal = proposal_of(prow)
    offered = [(s.entity, s.column) for s in proposal.sources]
    chosen = offered if sources is None else sources
    edited = chosen != offered or bool(fields)
    source_refs = _refs(loaded.source, chosen, "source")
    target_ref = rules.ref_for(loaded.target, proposal.target.entity, proposal.target.column)
    clean = rules.validate_entry("mapped", source_refs, fields or {})
    row, entry = await _new_entry(session, loaded, actor, "mapped", target_ref, source_refs, clean,
                                  "proposal_accepted", proposal_id)
    decision = "edited" if edited else "accepted"
    prow.status = decision
    _supersede(loaded.document, target_ref, proposal_id)
    record = _record(session, loaded, actor, decision, entry_id=row.entry_id, mapping_key=row.mapping_key,
                     proposal_id=proposal_id,
                     evidence=_evidence(loaded, target_ref, source_refs, proposal, None, entry),
                     before=None, after=entry)
    prow.resolved_decision_id = record.decision_id
    await session.flush()
    return row


async def reject(session: AsyncSession, loaded: Loaded, actor: Actor, proposal_id: uuid.UUID) -> None:
    prow = _proposal_row(loaded.document, proposal_id)
    proposal = proposal_of(prow)
    prow.status = "rejected"
    record = _record(session, loaded, actor, "rejected", entry_id=None, mapping_key=None, proposal_id=proposal_id,
                     evidence=_evidence(loaded, proposal.target, proposal.sources, proposal, None, None),
                     before=None, after=None)
    prow.resolved_decision_id = record.decision_id
    await session.flush()


async def change(session: AsyncSession, loaded: Loaded, actor: Actor, key: str, kind: str,
                 sources: list[tuple[str, str]], fields: dict[str, object]) -> MappingEntry:
    row = _entry_row(loaded.document, key)
    before = entry_of(row)
    source_refs = _refs(loaded.source, sources, "source") if sources else []
    clean = rules.validate_entry(kind, source_refs, fields)
    after = rules.Entry(key, kind, before.target, source_refs, clean, before.revision + 1)
    _write_entry(row, after)
    row.revision += 1
    row.provenance, row.provenance_by = "person", actor.email
    row.provenance_at = datetime.datetime.now(datetime.UTC)
    _record(session, loaded, actor, "changed", entry_id=row.entry_id, mapping_key=key, proposal_id=None,
            evidence=_evidence(loaded, before.target, source_refs, None, before, after), before=before, after=after)
    await session.flush()
    return row


async def remove(session: AsyncSession, loaded: Loaded, actor: Actor, key: str) -> None:
    """The target column loses its entry and is reported silent; the decision stays."""
    row = _entry_row(loaded.document, key)
    before = entry_of(row)
    _record(session, loaded, actor, "removed", entry_id=row.entry_id, mapping_key=key, proposal_id=None,
            evidence=_evidence(loaded, before.target, before.sources, None, before, None), before=before, after=None)
    loaded.document.entries.remove(row)
    await session.delete(row)
    await session.flush()


async def run_proposer(session: AsyncSession, loaded: Loaded) -> list[MappingProposal]:
    """Store ModelBox's candidates. No decision: a proposal decides nothing."""
    if loaded.source is None:
        raise rules.MappingError("the source model no longer exists")
    made = rules.propose(loaded.source, loaded.target, loaded.entries, loaded.proposals)
    rows = [MappingProposal(
        document_id=loaded.document.document_id, target_entity=p.target.entity, target_column=p.target.column,
        target_stable_id=p.target.stable_id,
        sources=[{"entity": s.entity, "column": s.column, "stable_id": s.stable_id} for s in p.sources],
        name_similarity=p.name_similarity, type_compatibility=p.type_compatibility, confidence=p.confidence,
        method=p.method, method_version=p.method_version) for p in made]
    loaded.document.proposals.extend(rows)
    await session.flush()
    return rows


# ---------------------------------------------------------------------------
# Decisions, exports and lineage
# ---------------------------------------------------------------------------
async def decisions(session: AsyncSession, document_id: uuid.UUID) -> list[MappingDecision]:
    result = await session.execute(select(MappingDecision).where(MappingDecision.document_id == document_id)
                                   .order_by(MappingDecision.decided_at, MappingDecision.decision_id))
    return list(result.scalars())


# ---------------------------------------------------------------------------
# Approving a document
# ---------------------------------------------------------------------------
class Refused(ValueError):
    """An approval the document's state does not allow (409)."""


#: What a model's schema content is, for an approval: tables, columns, types,
#: keys and constraints. Descriptions, classifications, business metadata and
#: canvas positions are not, and neither are the model's title and target
#: dialect: changing those alone leaves a mapping as it was approved.
_COLUMN_FIELDS = ("name", "data_type", "is_nullable", "is_primary_key", "is_unique", "is_foreign_key", "references",
                  "default_value", "check_expression", "identity", "computed_expression", "computed_persisted")
_ENTITY_FIELDS = ("entity_name", "entity_type", "primary_key", "unique_constraints", "check_constraints")
_RELATIONSHIP_FIELDS = ("from_ref", "to_ref", "from_columns", "to_columns", "cardinality")


def schema_content(model: SynthesizedModel) -> dict[str, Any]:
    """``model``'s schema content, in a fixed order, so the same schema always
    reads the same whatever order it was saved in."""
    def pick(obj: Any, names: tuple[str, ...]) -> dict[str, Any]:
        return {name: obj.model_dump(mode="json", include={name}).get(name) for name in names}

    entities = sorted(({**pick(e, _ENTITY_FIELDS),
                        "columns": sorted((pick(c, _COLUMN_FIELDS) for c in e.columns), key=lambda c: c["name"])}
                       for e in model.entities), key=lambda e: e["entity_name"])
    relationships = sorted((pick(r, _RELATIONSHIP_FIELDS) for r in model.relationships),
                           key=lambda r: json.dumps(r, sort_keys=True))
    return {"entities": entities, "relationships": relationships}


def schema_fingerprint(model: SynthesizedModel) -> str:
    """A digest of ``model``'s :func:`schema_content`."""
    return hashlib.sha256(json.dumps(schema_content(model), sort_keys=True).encode()).hexdigest()


def model_state(row: DataModel | None, model: SynthesizedModel | None) -> str | None:
    """What an approval records of one model: its schema fingerprint, or None
    once the model is deleted. A function of its own, so a test can show that
    comparing anything coarser (the version number) lapses an approval on a
    change that is not to the schema."""
    if row is None or model is None:
        return None
    return schema_fingerprint(model)


def covered(loaded: Loaded) -> dict[str, object]:
    """What an approval covers: the document's version and each model's schema."""
    return {"document": loaded.document.version,
            "source": model_state(loaded.source_row, loaded.source),
            "target": model_state(loaded.target_row, loaded.target)}


@dataclass(frozen=True)
class Standing:
    """A document's approval as it stands now.

    ``approval`` is the latest ``document_approved`` decision, or None.
    ``lapsed`` names what has moved since it: the document's version, or
    either model's schema content. An approval holds only while all three are
    as they were approved.
    """

    approval: MappingDecision | None = None
    lapsed: tuple[str, ...] = ()

    @property
    def approved(self) -> bool:
        return self.approval is not None and not self.lapsed

    @property
    def single_operator(self) -> bool:
        return self.approval is not None and bool(self.approval.evidence.get("single_operator_exception"))


def standing_of(covered: dict[str, object], rows: list[MappingDecision]) -> Standing:
    """The standing at ``covered`` (:func:`covered`), given the document's
    decisions (:func:`decisions`). The latest approval is the one with the
    highest ``sequence``, assigned under the document's row lock: the clock
    cannot order them, because two can share a timestamp."""
    approvals = [r for r in rows if r.decision == "document_approved"]
    if not approvals:
        return Standing()
    latest = max(approvals, key=lambda r: int(r.evidence["sequence"]))
    then = latest.evidence["covers"]
    lapsed = []
    if covered["document"] != then["document"]:
        lapsed.append(f"document moved from version {then['document']} to {covered['document']}")
    for key, name in (("target", "target model"), ("source", "source model")):
        if covered[key] == then[key]:
            continue
        lapsed.append(f"{name} deleted" if covered[key] is None else f"{name} schema changed")
    return Standing(latest, tuple(lapsed))


async def standing(session: AsyncSession, document: MappingDocument) -> Standing:
    """The document's standing now, without loading its entries."""
    target_row = await session.get(DataModel, document.target_model_id)
    assert target_row is not None  # the document cascades with its target
    source_id = document.source_model_id
    source_row = await session.get(DataModel, source_id) if source_id else None
    source = await read_model(session, source_id) if source_id and source_row is not None else None
    target = await read_model(session, document.target_model_id) or _EMPTY  # as load() reads it
    covered: dict[str, object] = {"document": document.version, "source": model_state(source_row, source),
                                  "target": model_state(target_row, target)}
    return standing_of(covered, await decisions(session, document.document_id))


async def lock(session: AsyncSession, document: MappingDocument) -> MappingDocument:
    """Lock the document's row and read it again, for the rest of the
    transaction, so two approvals cannot both see it unapproved. SQLite has
    no row locks and only re-reads."""
    await session.flush()
    return (await session.execute(
        select(MappingDocument).where(MappingDocument.document_id == document.document_id)
        .with_for_update().execution_options(populate_existing=True))).scalar_one()


@dataclass(frozen=True)
class Approvable:
    """What :func:`check_approval` allowed, and what it read to decide."""

    settlement: separation.Settlement
    completeness: str
    covers: dict[str, object]
    #: How many approvals the document already has.
    approvals: int


async def check_approval(session: AsyncSession, loaded: Loaded, approver_id: uuid.UUID, *,
                         single_operator_exception: bool = False) -> Approvable:
    """Allow ``approver_id`` to approve the document as it stands, or raise.

    Everything but the role, which is the route's. :func:`approve` calls it
    under the document's lock; the mapping page's list of what may be done
    calls it to read, so the two cannot disagree.
    """
    document = loaded.document
    rep = loaded.report()
    if not rep.complete:
        raise Refused(f"the document is not complete ({rep.pending} pending, {rep.silent} silent, "
                      f"{rep.in_drift + rep.orphaned} in drift): approve it once every target column is decided")
    rows = await decisions(session, document.document_id)
    covers = covered(loaded)
    current = standing_of(covers, rows)
    if current.approved:
        assert current.approval is not None
        raise Refused(f"already approved at version {document.version} by {current.approval.decided_by_email}")
    settlement = await separation.check_mapping_approval(session, document, rows, approver_id,
                                                         single_operator_exception=single_operator_exception)
    return Approvable(settlement, rep.summary(), covers, sum(r.decision == "document_approved" for r in rows))


async def approve(session: AsyncSession, loaded: Loaded, actor: Actor, *,
                  single_operator_exception: bool = False) -> MappingDecision:
    """Approve the document as it stands: an approver who did not shape it.

    The caller has locked the document (:func:`lock`) and loaded it after.
    Refused while the document is incomplete (a pending, silent or drifted
    target column), and when it is already approved as it stands. The
    separation check is looked up on its module at each call, so a test
    that replaces it sees the refusal disappear.

    Writes a ``document_approved`` decision recording what it covers (the
    document's version and each model's schema fingerprint, with the schema
    content behind it so that a later lapse can name what changed, and the
    model versions), without moving the document's version, which
    would lapse it at once; then the document's approval columns, the audit
    event, and a
    recorded exception when the approval is single-operator. The columns
    record the latest approval; whether it still holds is derived
    (:func:`standing`), never read from them.
    """
    document = loaded.document
    allowed = await check_approval(session, loaded, actor.user_id,
                                   single_operator_exception=single_operator_exception)
    settlement = allowed.settlement
    row = MappingDecision(
        decision_id=uuid.uuid4(), workspace_id=document.workspace_id, document_id=document.document_id,
        entry_id=None, proposal_id=None, mapping_key=None, decision="document_approved",
        decided_by_user_id=actor.user_id, decided_by_email=actor.email,
        evidence={"sequence": allowed.approvals + 1, "covers": allowed.covers,
                  "schemas": {"source": schema_content(loaded.source) if loaded.source is not None else None,
                              "target": schema_content(loaded.target)},
                  "model_versions": {"source": loaded.source_row.version_number if loaded.source_row else None,
                                     "target": loaded.target_row.version_number},
                  "titles": _live_titles(document, loaded.source_row, loaded.target_row),
                  "completeness": allowed.completeness, "single_operator_exception": settlement.exception})
    session.add(row)
    document.status, document.approved_by_user_id, document.approved_by_email = "approved", actor.user_id, actor.email
    document.approved_at = datetime.datetime.now(datetime.UTC)
    _audit(session, "MAPPING_DECIDED", actor, document,
           {"decision": "document_approved", "mapping_key": None, "proposal_id": None,
            "version": document.version, "single_operator_exception": settlement.exception})
    await session.flush()
    if settlement.exception:
        await decision_store.record_exception(
            session, decision_store.Recorder(actor.user_id, actor.email), document.workspace_id,
            "mapping_document", document.document_id, row.decision_id, settlement.excluded,
            {"members": settlement.members})
    return row


def _live_titles(document: MappingDocument, source: DataModel | None, target: DataModel) -> dict[str, str]:
    """Each model's title now; a deleted source keeps the title it had when the document was made."""
    return {"source": source.title if source is not None else document.source_model_title, "target": target.title}


def approved_titles(standing: Standing | None) -> dict[str, str] | None:
    """The titles the approval in force recorded, or None when none is in force."""
    if standing is None or not standing.approved or standing.approval is None:
        return None
    titles = standing.approval.evidence.get("titles")
    return dict(titles) if titles else None


def info(document: MappingDocument, target: DataModel, standing: Standing | None = None,
         source: DataModel | None = None) -> rules.DocumentInfo:
    """The document's heading. Approved, with who and when, only while its
    approval holds; otherwise draft.

    While an approval holds, the titles are the ones it recorded, so an
    approved export names the models as they were approved, and a model
    retitled since is noted beside its approved title. A title alone never
    lapses an approval. A draft shows the source title from when the document
    was made and the target's current title.
    """
    approved = standing is not None and standing.approved
    titles = approved_titles(standing)
    if titles is None:
        shown, since = {"source": document.source_model_title, "target": target.title}, {}
    else:
        live = _live_titles(document, source, target)
        shown, since = titles, {side: live[side] for side in ("source", "target") if live[side] != titles[side]}
    return rules.DocumentInfo(
        title=document.title, source_title=shown["source"], target_title=shown["target"],
        source_system=document.source_system, target_system=document.target_system, version=document.version,
        status="approved" if approved else "draft",
        approved_by=document.approved_by_email if approved else None,
        approved_at=document.approved_at.isoformat() if approved and document.approved_at else None,
        since_retitled=since)


async def export(session: AsyncSession, loaded: Loaded, fmt: str,
                 approval: Mapping[str, Any] | None = None) -> str:
    if fmt not in rules.EXPORTERS:
        raise rules.MappingError(f"format must be one of {', '.join(rules.EXPORTERS)}")
    rep = loaded.report()
    last: dict[str, str] = {}
    for d in await decisions(session, loaded.document.document_id):
        if d.mapping_key:
            last[d.mapping_key] = f"{d.decision} by {d.decided_by_email} at {d.decided_at.isoformat()}"
    levels = {str(r.level_id): r.name for r in (await session.execute(select(ClassificationLevel))).scalars()}
    doc = info(loaded.document, loaded.target_row, await standing(session, loaded.document), loaded.source_row)
    rows = rules.export_rows(doc, rep, loaded.source, last, levels)
    return rules.EXPORTERS[fmt](doc, rep, rows, approval)
